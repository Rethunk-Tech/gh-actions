# Testing an action before committing it

`actionlint` cannot validate a composite `action.yml` — it parses whatever file it's pointed
at *as a workflow*, so it throws bogus structural errors on an action's own inputs/outputs
schema and never catches anything real inside the action. `.github/workflows/ci.yml`'s `lint`
job scopes it to `.github/workflows/*.yml` only, and schema-validates `action.yml` files
separately with `check-jsonschema --builtin-schema vendor.github-actions` — this catches
structural mistakes (a missing `shell:`, a malformed input) but **nothing inside `${{ }}`**: a
schema-valid `action.yml` with a broken expression or a degenerate `hashFiles()` call still
passes clean.

The only thing that catches a broken expression, a bad cache key, or a caching mechanism that
silently never saves is actually running the action — locally with [`act`](https://github.com/nektos/act)
before committing (`scripts/act-callers.sh`, run by the lefthook pre-push hook runs `ci.yml`'s Linux self-test jobs and then the callers in `scripts/act-callers.txt` against this tree; both must pass for it to stamp; after a bare-stamped ancestor only the changed actions' self-tests, their `$/` users and the callers of those run (markdown outside the fixtures, descriptions and comment-only lines are no change, and a range with nothing else stamps at once), and it writes `action sha` lines to `~/.cache/nomad-hud/act-stamp-actions` alone, while a run of every job also writes the whole-sha `act-stamp`, the only stamp a reusable-workflow pin accepts), and in CI via `.github/workflows/ci.yml`'s self-test jobs (`test-setup-bun-cold`
→ `test-setup-bun-warm`, same pattern for `setup-nextjs-bun`, `setup-go`, `setup-python` and
`setup-rust`) after. Each gate-bearing action also gets a fixture that compiles/imports and
passes without its gate, so only the gate can catch it:

| Fixture | What the gate must catch |
| --- | --- |
| `go-app-broken` | errcheck violation |
| `go-app-badconfig` | invalid golangci-lint config fails lint and fmt |
| `go-app-failing` | one test fails without `-race` |
| `go-workspace-windows` | Windows-only compile error in a workspace module |
| `python-app-broken` | unused import |
| `go-app-race` | a data race |
| `go-app-unformatted` | lint-clean, not gofmt-formatted |
| `python-app-unformatted` | lint-clean, not ruff-formatted |
| `rust-app-broken` | a `len_zero` warning |
| `rust-app-unformatted` | clippy-clean, not rustfmt-formatted |
| `rust-app-failing` | clippy-clean and rustfmt-clean, one test panics |
| `rust-app-vulnerable` | smallvec 1.6.0, an advisory with a shipped fix |
| `python-app-failing` | one pytest assertion fails |
| `python-app-vulnerable` | jinja2 3.1.3, advisories with shipped fixes |
| `go-app-vulnerable` | golang-jwt/jwt v4.5.0, advisories with shipped fixes |
| `go-api-break` | `Parse` signature differs from the published go-semverish, undeclared in CHANGELOG |
| `go-api-break-declared` | the same break, declared under CHANGELOG `[Unreleased]` `### Removed`, so it passes |
| `go-unpublished` | module has no published base version, so gorelease skips successfully |
| `bun-app-vulnerable` | lodash 4.17.20, an advisory with a shipped fix, shared with `audit-bun` |
| `bun-app-failing` | one `bun test` assertion fails |

A few things that are easy
to get wrong when writing that kind of test:

- **`actions/cache` saves in the job's *post* phase, after every main step completes.**
  Calling an action that uses it twice within the *same job* will never see a hit on the
  second call — the first call's save hasn't happened yet. Test cold-vs-warm across two
  *separate* job runs (a `needs:`-chained pair, or two separate act invocations sharing one
  cache-server-path), not two calls in one job.
- Locally, use a real fixture with a real `bun.lock` — `bun install` in a scratch directory
  generates one; don't hand-write a plausible-looking lockfile.
- The self-tests run under act need three workarounds, all built into `scripts/act-callers.sh`: act
  cannot parse `uses: $/...`, so a scratch copy rewrites those to the sha; the copy is committed, since
  gorelease refuses a dirty tree; and every run gets a fresh cache dir, because `reset-self-test-caches`
  calls `gh`, which the runner image lacks, so a reused dir fails every cold assertion. Windows legs
  cannot run under act and are covered by CI on a canary only.
- act needs Docker and a persistent cache-server-path to actually exercise `actions/cache`
  restore/save; without it, cache steps are effectively no-ops in local testing.
- Any test fixture created for local iteration stays untracked/cleaned up before committing —
  `.github/test-fixtures/` is the one committed exception, used by `ci.yml`'s own self-test.
- **`setup-go`'s cold/warm pair is one job with a two-leg `max-parallel: 1` matrix**, not two
  jobs: its cache key contains `github.job`, so two differently-named jobs never share an
  exact key.
- **The other cold/warm job pairs are duplicated on purpose, once per action.** A duplication scan
  flags them. Collapsing the pairs into a matrix was measured and rejected: the blocks differ
  in fixture path, in which output they read (`cache-hit` vs `playwright-cache-hit`), and in
  what they assert afterwards, so a matrix needs a per-entry escape for most of what actually
  varies. `ci.yml` is the only thing that proves any action works; being obvious when it
  fails outranks being short.
- **Playwright browser-cache keys are the resolved package version, not the job name.** Each
  Playwright fixture therefore pins a *different* `@playwright/test` (1.64.1 / 1.65.0 / 1.63.0).
  Each must be at least 1.61.0, the first release whose `hostPlatform` maps `ubuntu26.04` and
  ships chromium download paths for it — an older pin fails on `ubuntu-latest` with
  "Playwright does not support chromium on ubuntu26.04-x64".
  Sharing one version lets two cold jobs race `playwright-<os>-<version>` after the reset job
  wipes the prefix. `playwright-directory` is covered by the skip-install workspace fixture:
  the pin lives only under `apps/web`, which is the Bastion/caldera/prepaudit shape.
- **`actions/cache`'s `cache-hit` output is tri-state, not boolean:**

  | Value | Meaning |
  | --- | --- |
  | `''` (empty) | Total miss — neither the exact key nor any `restore-keys` prefix matched |
  | `'false'` | A `restore-keys` partial match restored something, but not the exact key |
  | `'true'` | Exact key match |

  The Bun install-store cache deliberately has no `restore-keys`: bun never prunes its store,
  so a partial restore re-saves every stale version (measured 870MB against a fresh 263MB).
  `setup-go`'s cache does use them, and after restoring prunes the Go build cache to the
  entries the saving job used, since Go's own five-day trim lets each dependency change stack
  another build generation until the runner's disk fills.

  On a cold self-test run, assert `cache-hit != 'true'` — not emptiness, which would reject
  the harmless partial-match case when another fixture saved first in parallel.
