#!/usr/bin/env bash
# Usage: supersede-caches.sh NEW_KEY PREFIX CACHE_HIT
# Deletes this ref's cache entries whose key starts with PREFIX, except NEW_KEY, once NEW_KEY is
# itself listed (so a save really happened). Never fails the job: a token without
# `actions: write`, or any API error, logs a notice and exits 0.
set -u
key="${1:-}" prefix="${2:-}" hit="${3:-}"
note() { echo "::notice::superseded-cache cleanup: $1"; }
if [ -z "$key" ] || [ -z "$prefix" ]; then note "skipped, no cache key recorded (key='$key' prefix='$prefix')"; exit 0; fi
if [ "$hit" = "true" ]; then note "skipped, exact cache hit so nothing was saved"; exit 0; fi
if [ -z "${GH_TOKEN:-}" ] || [ -z "${GITHUB_REPOSITORY:-}" ] || [ -z "${GITHUB_REF:-}" ]; then
  echo "::notice::superseded-cache cleanup skipped: no token, repository or ref"
  exit 0
fi
listing=$(gh api --paginate -X GET "repos/$GITHUB_REPOSITORY/actions/caches" \
  -f ref="$GITHUB_REF" -f key="$prefix" -f per_page=100 \
  --jq '.actions_caches[] | "\(.id)\t\(.key)"' 2>&1) || {
  echo "::notice::superseded-cache cleanup skipped: could not list caches (grant 'actions: write' to enable it): ${listing%%$'\n'*}"
  exit 0
}
# Absent means the save did not happen (failed, or another job won the race): delete nothing.
if ! printf '%s\n' "$listing" | cut -f2 | grep -Fxq -- "$key"; then
  note "skipped, $key is not listed (save failed or lost a race)"; exit 0
fi
# The deps hash is hex, so what follows the first '-' after PREFIX is the caller's cache-key-suffix;
# entries with another suffix belong to another caller and stay.
tail_suffix() { local t="${1#"$prefix"}"; case "$t" in *-*) printf '%s' "${t#*-}" ;; esac; }
want=$(tail_suffix "$key")
printf '%s\n' "$listing" | while IFS=$'\t' read -r id k; do
  [ -n "$id" ] && [ "$k" != "$key" ] || continue
  case "$k" in "$prefix"*) ;; *) continue ;; esac
  [ "$(tail_suffix "$k")" = "$want" ] || continue
  if gh api -X DELETE "repos/$GITHUB_REPOSITORY/actions/caches/$id" >/dev/null 2>&1; then
    echo "deleted superseded cache $k"
  else
    echo "::notice::superseded-cache cleanup could not delete $k (needs 'actions: write')"
  fi
done
exit 0
