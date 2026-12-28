# Why `setup-nextjs-bun` does not compose `setup-bun`

`setup-nextjs-bun` does not compose `setup-bun`, even though GitHub's `$/` syntax would allow
it. Nesting composite actions triggers a still-open runner bug
([actions/runner#2009](https://github.com/actions/runner/issues/2009),
[#2030](https://github.com/actions/runner/issues/2030)): an expression-valued `path:` on
`actions/cache` at nesting depth ≥2 can fail to resolve in the post step, so the cache never
saves (the key itself is fine — cached in job state).

A runner maintainer on #2009 says the bug is triggered by a local (`uses: ./path`) composite
reference and avoided by a remote one (`uses: owner/repo/path@ref`); whether `$/` counts as
local has no public answer yet. Given that ambiguity, `setup-nextjs-bun` duplicates
`setup-bun`'s core steps instead of composing them.

Two consequences that matter if you touch either action:

1. **Shared steps are checked.** `scripts/check-setup-bun-drift.py` fails the lint job and
   the `setup-bun-drift` gate when Bun version resolution, the install-store cache, extra-path
   cache, or the Playwright branch diverges. A difference that stays is an exception in that
   script, reviewed with the change. The steps stay duplicated; the actions are not composed.
2. `setup-nextjs-bun`'s own `.next/cache` step resolves its path via `$GITHUB_ENV` in the
   guard step rather than an inline `inputs.working-directory` expression — this keeps it safe
   at nesting depth 1, but **a consumer that wraps this action inside their own local
   composite reintroduces the exact bug at depth 2.** Don't nest either action inside a
   further local composite; say so if you're writing a README section a consumer might copy.

Re-evaluate composing via `$/` once #2009/#2030 close, or once the local-vs-`$/` question has
a public answer.

## Why `oven-sh/setup-bun` and not a hand-rolled install

One of two non-`actions/*` dependencies in this repo (the other is `astral-sh/setup-uv`). `oven-sh` is the same org that publishes Bun
itself (not an unrelated third party), `setup-bun` is actively maintained and SHA-pins its own
dependencies internally, and it does real work that would have to be reimplemented to drop it — Windows needs a genuinely different install mechanism
than Linux/macOS, and this repo's own `bun-version-file` fallback (reading a version from
`package.json`'s `packageManager` field) is exactly the resolution logic `setup-bun` already
implements. A bare `curl | bash` alternative would also be a supply-chain *regression*: a
SHA-pinned action reference is an immutable, auditable artifact; a curl-piped install script
from a live URL has no equivalent pin.
