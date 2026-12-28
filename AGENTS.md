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

**Shipped:** `setup-bun`, `setup-nextjs-bun`, `setup-go`, `setup-python`, `setup-rust`, `setup-canon`, `setup-gate`, `audit-bun`.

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

`actionlint` and the `action.yml` schema check never catch a broken `${{ }}` expression or cache key; only running the action does. Read `docs/testing.md` before changing an action, a self-test or a fixture.

**A cache step is a speed-up, never a gate.** Nothing to save, a failed save or a failed restore warns and the job goes on; only the work the cache stands in for can fail the job. Match what goes into a cache by what the tool actually wrote, not by one source: the Supabase CLI pulls from ghcr.io and falls back to ECR, so a save step that listed only ECR images passed `docker save` no arguments and failed every Supabase job in three repos.

## `setup-nextjs-bun` and `setup-bun`

Do not compose them, and do not nest either action inside a further local composite: its cache then never saves. Shared steps stay duplicated, checked by `scripts/check-setup-bun-drift.py`. Why, and why `oven-sh/setup-bun`: `docs/setup-nextjs-bun.md`.

## Gate

Judge on CPU, since load from other work skews wall time. `gate` runs actionlint over the
workflows and, for each fixture `gate --list` detects under `.github/test-fixtures/`
(`rust-app-broken` included), the
fixture's own checks (biome for the JS ones; `go build ./...`, `golangci-lint run --allow-parallel-runners ./...`,
and `go test -race ./...` chained in `go-app`; govulncheck runs separately in `go-app-vuln`). The CI jobs that exercise the composite
actions themselves need a GitHub runner and are not reproducible locally. The `go-app` chain is the
slowest step cold. No oversubscription and no duplicated steps.

`.gate.toml` holds the repository-root checks detection cannot see, and `[detect] exclude` for fixtures that fail by design (gate still runs every directory CI names via `working-directory`).
