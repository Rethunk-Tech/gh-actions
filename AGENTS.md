# AGENTS.md

Internals for anyone — human or model — changing this repository. To *use* an action from
here, read [HUMANS.md](HUMANS.md).

## File map

| Path | Holds |
| --- | --- |
| [README.md](README.md) | Orientation and the documentation index |
| [HUMANS.md](HUMANS.md) | Consuming an action from another repo — inputs, outputs, pinning |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Process — commit style, testing, how to add a new action |
| [SECURITY.md](SECURITY.md) | Vulnerability reporting and trust boundary |

`CHANGELOG.md` carries the version history: changes go under `## [Unreleased]`, and `rgit release vN.M` dates that section, tags with it as the annotation and pushes the tag. `.github/workflows/release.yml`
turns that tag's own annotation into the GitHub Release, and moves the floating `vN` tag to it when it is the newest `vN.M` release. HUMANS.md sends consumers to the releases page to find the current version, so a tag
without a Release silently makes that instruction wrong.

## What this repo is

Composite GitHub Actions shared across the fleet (multiple orgs: Rethunk-Tech, Rethunk-AI,
Albino-Geek-Services, Citadel-Inc, and others), built to remove copy-pasted CI boilerplate —
Bun/Next.js/Go/Python/Rust toolchain setup, dependency caching — that was drifting independently per repo.
Public, not Marketplace-listed: Marketplace adds a global-uniqueness naming requirement, a
root-only/no-workflows repo constraint, and public-discoverability overhead for zero
functional gain over a plain public repo, which is all `uses: owner/repo/path@ref`
cross-org referencing actually needs.

**The goal is maintainable unity across the fleet, not preserving every repo's existing
quirk.** An input earns a place here only when a real caller genuinely needs it (evidenced by
grepping actual usage, never "this seems useful") — but the reverse also holds: standardizing
a whole workflow file, or dropping a repo-specific step, is in scope even when it costs that
one repo some bespoke behavior, if the fleet-wide result is easier to maintain. Don't treat
"repo X currently does it differently" as a constraint to design around by default — treat it
as a candidate for the fleet to converge on, and make that call explicitly rather than
defaulting to preserving variance.

## Status

**Shipped:** `setup-bun`, `setup-nextjs-bun`, `setup-go`, `setup-python`, `setup-rust`, `setup-canon`, `audit-bun`.

`setup-rust` has one caller (`Rethunk-Tech/heft`, 6 setup sites) and
was built anyway. heft's `Swatinem/rust-cache` and `dtolnay/rust-toolchain` are not
GitHub-owned, so every heft job depended on third-party actions no org allowlist here vouches
for.

## Conventions every action here follows

- **A changed default (tool version or input) needs every consumer already fixed, or a new
  major.** It never ships in a "bump to latest" minor.
- **No `actions/checkout`.** The caller does that first, before the `uses:` line — standard
  composite-action convention.
- **No project-specific build/test steps** — those are commands that vary too much per repo to
  centralize; they stay in the caller's own job. The standardized test gates are the
  deliberate test exception: `setup-go`'s opt-in `run-test` always runs `go test ./...` and its
  opt-in `run-test-race` always runs `go test -race ./...`,
  `setup-python`'s opt-in `run-test` always runs `uv run pytest`,
  `setup-rust`'s opt-in `run-test` always runs `cargo test --locked --all-targets`, and
  `setup-bun`'s opt-in `run-test` always runs `bun test`.
  **Lint/security-gate steps are the other deliberate exception**
  (`setup-go`'s opt-in `run-lint`/`run-fmt`/`run-gorelease` and its default-on `run-govulncheck`, `setup-python`'s
  `run-ruff`/`run-ruff-format`/`run-audit`, `setup-rust`'s `run-clippy`/`run-fmt`/`run-audit`, and
  `setup-bun`'s `run-audit`, all off by default except `run-govulncheck`):
  unlike build/test, the fleet's callers invoke the same tools for its language
  (`golangci-lint` and `govulncheck` for Go; `ruff` and `uv audit` for Python;
  `cargo clippy --locked --all-targets -- -D warnings`, `cargo fmt --all -- --check` and `cargo audit` for Rust, whose `run-*` inputs only the self-tests exercise: heft runs fmt, clippy and test through `gate`;
  `audit-bun/audit.ts` for Bun).
  Go and Python vary only version/args — real passthrough inputs, not a project-defined verb — and Rust's and Bun's commands
  do not vary at all. `setup-bun` calls `audit-bun/audit.ts` rather than keeping a second auditor. Centralizing them converges the fleet onto one reviewed SHA pin instead of
  per-repo pins. Each such gate runs
  with `continue-on-error: true` behind a final gate step (never plain fail-fast) so enabling
  more than one still surfaces every finding in one run. A caller whose exact invocation
  doesn't fit (custom JSON-gating, non-cancelling separate jobs by design) just doesn't set the
  input and keeps its own step — this exception doesn't extend to a project's actual
  build/test commands, which stay out per the rule above.
- **A new step inside an action may only `uses:` a GitHub-owned action (`actions/*`).** The
  existing `oven-sh/setup-bun` and `astral-sh/setup-uv` pass as verified-Marketplace actions;
  nothing else does. GitHub checks actions nested inside a
  composite against each consuming org's allowlist, and Rethunk-AI allows only GitHub-owned,
  verified-Marketplace, and `Rethunk-Tech/gh-actions/*` actions. Nested
  `golangci/golangci-lint-action` is not on that allowlist, so `setup-go` downloads golangci-lint itself.
- **Every wrapped action is SHA-pinned** with a `# vX.Y.Z` comment. This
  repository is excluded from the repo-ops dependency sweep, so a wrapped action's bump, major
  or not, is a manual, reviewed change here.
- **No inline `${{ inputs.* }}` interpolation inside a `run:` body.** Script-injection
  surface — GitHub's own hardening guidance warns against it. Every value goes in via `env:`
  and is referenced as a shell variable. `actions/upload-pages-artifact` (a first-party
  composite) is the reference pattern: `env: INPUT_PATH: ${{ inputs.path }}` then
  `run: tar --directory "$INPUT_PATH" ...`.
- **A value that may legitimately contain multiple space-separated tokens** (e.g.
  `install-args`, `playwright-browsers`) is *branched* on empty vs non-empty, not
  interpolated bare — an empty value word-splits or throws depending on the downstream CLI's
  own argument parsing, breaking every default-path consumer that leaves the input unset.
  Where the non-empty branch does intentionally rely on word-splitting a multi-token value,
  mark it explicitly:

  ```bash
  # VALUE may hold multiple space-separated tokens; word-splitting is intentional.
  # shellcheck disable=SC2086
  some-command $VALUE
  ```

  A `shellcheck disable=` directive cannot carry trailing prose on the same line — the
  explanation goes on the line above, or shellcheck fails to parse the directive itself.

## Testing an action before committing it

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
before committing (`scripts/act-callers.sh`, run by the lefthook pre-push hook whenever a file under an action directory or `scripts/` changes, runs `ci.yml`'s Linux self-test jobs and then the callers in `scripts/act-callers.txt` against this tree; both must pass for it to stamp; after a bare-stamped ancestor only the changed actions' self-tests and their `$/` users run, and it writes `action sha` lines to `~/.cache/nomad-hud/act-stamp-actions` alone, while a run of every job also writes the whole-sha `act-stamp`, the only stamp a reusable-workflow pin accepts), and in CI via `.github/workflows/ci.yml`'s self-test jobs (`test-setup-bun-cold`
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
  varies. This file is the only thing that proves any action works; being obvious when it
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

**A cache step is a speed-up, never a gate.** Nothing to save, a failed save or a failed restore warns and the job goes on; only the work the cache stands in for can fail the job. Match what goes into a cache by what the tool actually wrote, not by one source: the Supabase CLI pulls from ghcr.io and falls back to ECR, so a save step that listed only ECR images passed `docker save` no arguments and failed every Supabase job in three repos.

## The one design decision worth understanding before touching `setup-nextjs-bun`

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

## Gate

Judge on CPU, since load from other work skews wall time. `gate` runs actionlint over the
workflows and, for each fixture `gate --list` detects under `.github/test-fixtures/`
(`rust-app-broken` included), the
fixture's own checks (biome for the JS ones; `go build ./...`, `golangci-lint run --allow-parallel-runners ./...`,
and `go test -race ./...` chained in `go-app`; govulncheck runs separately in `go-app-vuln`). The CI jobs that exercise the composite
actions themselves need a GitHub runner and are not reproducible locally. The `go-app` chain is the
slowest step cold. No oversubscription and no duplicated steps.

`.gate.toml` holds the repository-root checks detection cannot see, and `[detect] exclude` for fixtures that fail by design (gate still runs every directory CI names via `working-directory`).

| Exception | Why |
| --- | --- |
| `go-app-failing` | excluded even though CI only passes it as `go-version-file` (detection would not pick it up as a working-directory the way it does the others) |
| `go-app-vulnerable` | govulncheck runs separately in `go-app-vuln`; excluded from success-path detection |
| `bun-app-vulnerable` | not excluded: biome and `bun test` still pass; only the audit gate fails |
