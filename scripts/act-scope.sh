#!/usr/bin/env bash
# Sourced by act-callers.sh. Files behaviour_free.py proves inert are ignored. act_scope REPO TREE BASE REF prints the actions whose self-tests must rerun:
# those changed between BASE and REF plus every action that reaches one through `uses: $/<action>`.
# Returns 1 (run everything) when BASE is not an ancestor of REF or a changed file is neither an action's
# nor a root-level file, since ci.yml, scripts and shared files can change any job.
act_scope() {
  local repo=$1 tree=$2 base=$3 ref=$4 actions=() d f top a b grew
  local -A hit=()
  for d in "$tree"/*/; do
    [ -f "${d}action.yml" ] && actions+=("$(basename "$d")")
  done
  git -C "$repo" merge-base --is-ancestor "$base" "$ref" 2>/dev/null || return 1
  while IFS= read -r f; do
    case "$f" in
      '') continue ;;
    esac
    ! python3 -I "${BASH_SOURCE[0]%/*}/behaviour_free.py" "$repo" "$base" "$ref" "$f" || continue
    case "$f" in
      */*) top=${f%%/*} ;;
      *) continue ;;
    esac
    [[ " ${actions[*]} " == *" $top "* ]] || return 1
    hit[$top]=1
  done < <(git -C "$repo" -c core.quotePath=false diff --name-only --no-renames "$base" "$ref")
  grew=1
  while [ "$grew" = 1 ]; do
    grew=0
    for a in "${actions[@]}"; do
      [ -z "${hit[$a]:-}" ] || continue
      for b in "${!hit[@]}"; do
        if grep -rqE "uses: \\\$/$b(/|[[:space:]]|$)" "$tree/$a"; then
          hit[$a]=1
          grew=1
          break
        fi
      done
    done
  done
  [ ${#hit[@]} -eq 0 ] || printf '%s\n' "${!hit[@]}"
}
