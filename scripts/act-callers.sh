#!/usr/bin/env bash
# Runs real downstream callers' CI jobs under act against this tree (or REF), so a changed
# default or input contract fails here instead of across the fleet after a pin bump.
# Usage: scripts/act-callers.sh [REF]   (default: the working tree's HEAD)
# ACT_CALLERS_ONLY=substr limits the run to matching callers (and skips the self-tests); logs stay
# in ~/.cache/act-callers. ACT_CALLERS_SELFTEST=only runs just the self-tests, =0 skips them; ACT_CALLERS_FULL=1 runs every self-test job, ignoring the stamped scope.
# Callers: scripts/act-callers.txt, one "Org/repo workflow job [act args...]" per line. A caller
# pinning a tag instead of a 40-hex sha is skipped, which blocks the stamp.
# A ref whose sha is already stamped exits at once (the pre-push hook reruns this after the full pass).
# Self-tests: ci.yml's Linux jobs, run on a rewritten committed copy of REF with a fresh cache dir.
# A full pass (self-tests and every caller ran and passed, none skipped, no ACT_CALLERS_ONLY) stamps REF's sha into
# ~/.cache/nomad-hud/act-stamp, which nomad-hud's guard requires before a push, tag or pin bump, and each
# action retested into act-stamp-actions ("action sha" lines). With a bare-stamped ancestor, the self-tests run
# only the actions changed since it (plus their `$/` users, scripts/act-scope.sh) and their callers, and write
# only their lines, never the bare sha; other changes run every job and write both. A range with no behaviour
# change (scripts/behaviour_free.py) runs nothing and writes both.
set -euo pipefail

here=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=scripts/act-scope.sh
. "$here/scripts/act-scope.sh"
ref=${1:-HEAD}
src=${ACT_CALLERS_SRC:-$(bosun roots 2>/dev/null | grep com.github | head -1)}
src=${src:-/usr/local/src/com.github}
logs=${XDG_CACHE_HOME:-$HOME/.cache}/act-callers
only=${ACT_CALLERS_ONLY:-}
selftest=${ACT_CALLERS_SELFTEST:-}
mkdir -p "$logs"
for t in act docker; do
  command -v "$t" >/dev/null || {
    echo "act-callers: $t not installed" >&2
    exit 1
  }
done

# The pre-push hook reruns this after a stamped full pass; a push that waits that long outlives its ssh session.
stamp=$HOME/.cache/nomad-hud/act-stamp
if [ -z "$only" ] && [ -z "$selftest" ] && [ "$(cat "$stamp" 2>/dev/null)" = "$(git -C "$here" rev-parse "$ref")" ]; then
  echo "act-callers: $ref already passed in full, stamp is current"
  exit 0
fi

# One run at a time: act's container and volume names and self-tests.log are shared across runs.
lock=${XDG_RUNTIME_DIR:-$logs}/act-callers.lock
exec 8>"$lock"
flock -n 8 || {
  echo "act-callers: another run holds $lock; waiting up to ${ACT_CALLERS_LOCK_WAIT:-1800}s" >&2
  flock -w "${ACT_CALLERS_LOCK_WAIT:-1800}" 8 || {
    echo "act-callers: gave up waiting for $lock" >&2
    exit 1
  }
}

tmp=$(mktemp -d "${TMPDIR:-/var/tmp}/act-callers.XXXXXX")
# Under the lock, any act-CI-self-tests-* container or volume is this run's or a killed run's leftover.
# shellcheck disable=SC2329 # invoked by the EXIT trap
cleanup() {
  local ids
  ids=$(docker ps -aq --filter name=act-CI-self-tests- 2>/dev/null || true)
  # shellcheck disable=SC2086 # ids is a word list of container ids
  [ -z "$ids" ] || docker rm -f -v $ids >/dev/null 2>&1 || true
  ids=$(docker volume ls -q --filter name=act-CI-self-tests- 2>/dev/null || true)
  # shellcheck disable=SC2086
  [ -z "$ids" ] || docker volume rm -f $ids >/dev/null 2>&1 || true
  rm -rf --one-file-system -- "$tmp"
}
trap cleanup EXIT
trap 'exit 143' TERM INT HUP
mkdir "$tmp/tree"
git -C "$here" archive "$ref" | tar -x -C "$tmp/tree"
sha=$(git -C "$here" rev-parse "$ref")

# act cannot parse `uses: $/...` (same-repo reference), so a copy points those at the pinned sha.
rewrite_self_refs() { sed -i -E "s#uses: \\\$/([^ ]+)#uses: Rethunk-Tech/gh-actions/\1@$2#" "$1"/*/action.yml; }

selftests_passed() {
  grep -Fxq "Error: Job 'all-checks' failed" "$1" &&
    ! grep -Eq "^Error: Job '.*' failed" < <(grep -vFx "Error: Job 'all-checks' failed" "$1") &&
    grep -q "Job succeeded" "$1"
}

# Scoped run: after a stamped sha, only the changed actions' test jobs and callers run;
# an unresolvable change, or no stamped ancestor, runs them all.
all_actions=() tested="" scope_set="" base=""
for d in "$tmp/tree"/*/; do
  [ -f "${d}action.yml" ] && all_actions+=("$(basename "$d")")
done
if [ -z "$only" ] && [ "$selftest" != 0 ]; then
  tested=$(printf '%s\n' "${all_actions[@]}")
  base=$(grep -m1 -E '^[0-9a-f]{40}$' "$stamp" 2>/dev/null || true)
  if [ -z "${ACT_CALLERS_FULL:-}" ] && [ -n "$base" ] && scoped=$(act_scope "$here" "$tmp/tree" "$base" "$sha"); then
    tested=$scoped scope_set=1
  fi
fi
# Nothing changed behaviour since a sha that passed every job, so this one passes too.
if [ -n "$scope_set" ] && [ -z "$tested" ] && [ -z "$selftest" ]; then
  for a in "${all_actions[@]}"; do echo "$a $sha"; done >"$stamp-actions.tmp"
  mv "$stamp-actions.tmp" "$stamp-actions"
  echo "$sha" >"$stamp.tmp"
  mv "$stamp.tmp" "$stamp"
  echo "act-callers: no behaviour change since ${base:0:12}, stamped $ref"
  exit 0
fi

# act-latest lacks tools GitHub's ubuntu runner ships; add each one only when missing, so callers'
# own steps run as they do in CI. Docker's layer cache makes this a no-op after the first build.
image=act-callers-runner:latest
docker build -q -t "$image" - >/dev/null <<'DOCKERFILE'
FROM catthehacker/ubuntu:act-latest
RUN missing=""; for t in shellcheck; do command -v "$t" >/dev/null || missing="$missing $t"; done; \
    if [ -n "$missing" ]; then apt-get update && apt-get install -y --no-install-recommends $missing && rm -rf /var/lib/apt/lists/*; fi
RUN command -v rustup >/dev/null || { \
      curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable; }
ENV PATH=/root/.cargo/bin:$PATH
RUN command -v google-chrome >/dev/null || { \
      curl -fsSLo /tmp/chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb && \
      apt-get update && apt-get install -y --no-install-recommends /tmp/chrome.deb && \
      rm -rf /tmp/chrome.deb /var/lib/apt/lists/*; }
DOCKERFILE

fail=0 ran=0 skipped=0 selftested=0
# ci.yml's self-tests are the only run of an action's own contract. Workarounds for act: the
# rewritten tree is committed (gorelease refuses a dirty repo), and every run gets a fresh cache
# dir because reset-self-test-caches needs `gh`, which the image lacks. Windows legs cannot run.
if [ -z "$only" ] && [ "$selftest" != 0 ]; then
  self="$tmp/self"
  cp -a "$tmp/tree" "$self"
  rewrite_self_refs "$self" "$sha"
  if [ -n "$scope_set" ]; then
    # The pre-push hook reruns this after a pass: a scope already stamped at this sha has nothing left to run.
    if [ -z "$selftest" ] && [ -n "$tested" ]; then
      stamped=1
      while read -r a; do
        grep -qx "$a $sha" "$stamp-actions" 2>/dev/null || stamped=0
      done <<<"$tested"
      [ "$stamped" -eq 0 ] || {
        echo "act-callers: $ref already passed for the changed actions, per-action stamp is current"
        exit 0
      }
    fi
    ci="$self/.github/workflows/ci.yml"
    for j in $(yq '.jobs | keys | .[]' "$ci"); do
      a=""
      for c in "${all_actions[@]}"; do
        case "$j" in "test-$c" | "test-$c-"*) [ ${#c} -gt ${#a} ] && a=$c ;; esac
      done
      [ -n "$a" ] || continue
      [[ $'\n'$tested$'\n' == *$'\n'$a$'\n'* ]] || yq -i ".jobs.\"$j\".if = \"github.event_name == 'act-skip'\"" "$ci"
    done
    echo "act-callers: scoped to ${tested:-no actions} since ${base:0:12}"
  fi
  # The image has no `gh`, so the reset step could only report every cache as surviving; each act run starts on a fresh cache dir, which is already cold. The step stays, because the lint job reads it.
  yq -i '.jobs."reset-self-test-caches".steps[0]."continue-on-error" = true' "$self/.github/workflows/ci.yml"
  # act names a job's container from workflow name + job name alone, so the copy's name must not
  # equal any caller's ("CI"), or its lint job collides with theirs.
  yq -i '.name = "CI self-tests"' "$self/.github/workflows/ci.yml"
  git -C "$self" init -q
  git -C "$self" add -A
  git -C "$self" -c user.name=act -c user.email=act@local commit -qm act
  # all-checks needs the Windows jobs act skips, so it always fails; any other failed job counts.
  # act honours strategy.max-parallel, so setup-go's cold/warm pair stays ordered.
  act_selftests() { (cd "$self" && act push -W .github/workflows/ci.yml --concurrent-jobs 6 --matrix os:ubuntu-latest \
    -P "ubuntu-latest=$image" --pull=false --rm --cache-server-path "$(mktemp -d "$tmp/cache.XXXXXX")" \
    --local-repository "Rethunk-Tech/gh-actions@$sha=$self"); }
fi

# Pass 1 makes every pin copy before anything runs in parallel; the jobs are then started together.
c_name=() c_dir=() c_wf=() c_job=() c_extra=() c_args=() c_key=()
while read -r repo wf job extra; do
  case "$repo" in '' | '#'*) continue ;; esac
  [ -z "$only" ] || [[ $repo == *"$only"* ]] || continue
  dir="$src/$repo"
  if [ ! -d "$dir/.git" ]; then
    echo "act-callers: skip $repo (no clone at $dir)"
    skipped=$((skipped + 1))
    continue
  fi
  if [ -n "$scope_set" ]; then
    used=0
    for a in $tested; do
      ! grep -q "Rethunk-Tech/gh-actions/$a@" "$dir/.github/workflows/$wf" || used=1
    done
    [ "$used" -eq 1 ] || continue
  fi
  # Every gh-actions pin the caller uses maps to this tree, with `$/` pointed at the caller's pin.
  mapfile -t pins < <(grep -ho 'Rethunk-Tech/gh-actions/[^@]*@[0-9a-f]\{40\}' "$dir/.github/workflows/$wf" | sed 's/.*@//' | sort -u)
  [ ${#pins[@]} -gt 0 ] || {
    echo "act-callers: skip $repo (no gh-actions sha pin in $wf; a tag pin is not resolved)"
    skipped=$((skipped + 1))
    continue
  }
  args=()
  for p in "${pins[@]}"; do
    copy="$tmp/pin-$p"
    [ -d "$copy" ] || {
      cp -a "$tmp/tree" "$copy"
      rewrite_self_refs "$copy" "$p"
    }
    args+=(--local-repository "Rethunk-Tech/gh-actions@$p=$copy")
  done
  # act's container name derives only from workflow name + job name, so equal pairs must not overlap.
  key=$(yq ".name + \"/\" + (.jobs.\"$job\".name // \"$job\")" "$dir/.github/workflows/$wf" | tr -c 'A-Za-z0-9\n' _)
  c_key+=("$key")
  c_name+=("$repo") c_dir+=("$dir") c_wf+=("$wf") c_job+=("$job") c_extra+=("$extra") c_args+=("${args[*]}")
done < <([ "$selftest" = only ] || cat "$here/scripts/act-callers.txt")
ran=${#c_name[@]}

# Each caller gets its own cache dir (a shared cache db would be contended, and this one stays warm
# between runs); callers sharing a container name (c_key) take turns; results go to $tmp/rc.* and are reported in order after the wait.
run_caller() {
  local i=$1 log cache
  local -a pinargs
  log="$logs/$(basename "${c_name[i]}")-${c_job[i]}.log"
  cache="$logs/cache/${c_name[i]//\//_}-${c_job[i]}"
  read -r -a pinargs <<<"${c_args[i]}"
  mkdir -p "$cache"
  local t=$SECONDS rc=0
  # shellcheck disable=SC2086 # extra holds the caller line's own act flags
  (flock 9 && cd "${c_dir[i]}" && act push -W ".github/workflows/${c_wf[i]}" -j "${c_job[i]}" "${pinargs[@]}" \
    -P "ubuntu-latest=$image" --pull=false --rm --cache-server-path "$cache" ${c_extra[i]}) 9>"$tmp/lock.${c_key[i]}" >"$log" 2>&1 || rc=$?
  echo "$rc $((SECONDS - t))" >"$tmp/rc.$i"
}
report() { # NAME LOG LABEL
  local rc secs
  read -r rc secs <"$tmp/rc.$1"
  if [ "$rc" -eq 0 ]; then
    echo "act-callers: ok   $3 (${secs}s)"
  else
    echo "act-callers: FAIL $3 (${secs}s)"
    grep -E '❌|::error|Error:' "$2" | tail -8 >&2
    echo "act-callers: full log $2" >&2
    fail=1
  fi
}

if [ -n "${self:-}" ]; then
  (
    t=$SECONDS
    act_selftests >"$logs/self-tests.log" 2>&1 || true
    # all-checks needs the Windows jobs act skips, so it always fails; any other failed job counts.
    rc=1
    if selftests_passed "$logs/self-tests.log"; then rc=0; fi
    echo "$rc $((SECONDS - t))" >"$tmp/rc.self"
  ) &
fi
for i in "${!c_name[@]}"; do run_caller "$i" & done
wait

if [ -n "${self:-}" ]; then
  report self "$logs/self-tests.log" "self-tests ci.yml"
  [ -s "$tmp/rc.self" ] && [ "$(cut -d' ' -f1 "$tmp/rc.self")" -eq 0 ] && selftested=1
fi
for i in "${!c_name[@]}"; do
  report "$i" "$logs/$(basename "${c_name[i]}")-${c_job[i]}.log" "${c_name[i]} ${c_wf[i]}/${c_job[i]}"
done

echo "act-callers: $ran caller job(s) run, $skipped skipped, ref $ref"
if [ "$fail" -eq 0 ] && [ "$selftested" -eq 1 ] && { [ "$ran" -gt 0 ] || [ -n "$scope_set" ]; } && [ "$skipped" -eq 0 ] && [ -z "$only" ]; then
  mkdir -p "$(dirname "$stamp")"
  # act-stamp-actions: one "action sha" line per action, kept from earlier runs unless retested now.
  for a in "${all_actions[@]}"; do
    if [[ $'\n'$tested$'\n' == *$'\n'$a$'\n'* ]]; then
      echo "$a $sha"
    else
      awk -v a="$a" '$1 == a' "$stamp-actions" 2>/dev/null || true
    fi
  done >"$stamp-actions.tmp"
  mv "$stamp-actions.tmp" "$stamp-actions"
  # The bare sha claims every action passed, so only a run of every job writes it.
  if [ -z "$scope_set" ]; then
    echo "$sha" >"$stamp.tmp"
    mv "$stamp.tmp" "$stamp"
  fi
fi
exit "$fail"
