# Changelog

Notable changes to the shared actions and workflows. Versions are `vN.M` tags; the floating `vN` tag follows the newest `vN.M`.

## [Unreleased]

## [1.40] - 2026-12-28

### Added

- setup-gate: put the pinned, checksum-verified gate CLI (v0.14.0) on PATH, so callers need no gate pin of their own.

### Fixed

- act-callers: a range with no behaviour change (markdown, descriptions, comment-only lines) stamps and exits without running act, and a scoped run starts only the callers of the changed actions.

## [1.39] - 2026-12-24

### Added

- setup-canon: put a pinned canon CLI on PATH, so `gate` runs `canon verify` in CI.

### Changed

- Pinned GitHub Actions updated: codeql-action, scorecard-action, setup-node and setup-uv.

### Fixed

- setup-go: report successful gorelease checks with no inferred base as skips.
- ci: bound the actionlint download curl retries with `--retry-max-time 120`.
- setup-go: share token validation for lint, govulncheck, and gorelease versions.
- setup-go: disable build-cache pruning and report cache mode off on untrusted events.
- audit-bun: skip non-semver packument keys when picking the newest stable version.
- gate: rust-app-unformatted expected-failure runs `cargo fmt --all -- --check`, matching setup-rust.
- act-callers: require the all-checks failure before stamping self-tests as passed.
- setup-go: a failed build-cache prune warns and saves the cache unpruned instead of failing the job.
- ci: the self-test cache reset retries a failed cache listing and counts it as a surviving cache instead of as empty, and now resets `setup-go-mod-` caches.
- setup-bun and setup-nextjs-bun: resolve Playwright ranges from the install root's lockfile in workspaces.
- setup-go: literal cache-dependency-path entries containing spaces hash the file instead of resolving to `no-modules`.
- CI schema validation now includes nested post-action manifests.
- audit-bun: inherit `bun why` stderr so its output cannot fill an unread pipe.
- audit-bun: reject invalid output and empty reports from failed audit processes.
- check-setup-bun-drift: report setup-bun's missing cache `if` accurately.
- The gorelease self-test jobs set their fixtures' go line from go-semverish's newest published release, so a go-semverish bump no longer turns the self-test red.

## [1.38] - 2026-12-14

### Changed

- setup-go: golangci-lint defaults to v2.16.0.

### Fixed

- setup-rust: prune unused Cargo build units before saving a fallback-restored cache, preventing stale artifacts from accumulating across lockfile changes.
- act-callers: runs are serialized with a lock, and leftover self-test containers and volumes are removed on exit.

## [1.37] - 2026-12-07

- setup-go deletes the cache entries a new save supersedes (same job, same key suffix), so each go.sum change no longer leaves a ~0.5-0.9 GB stale entry for 7 days. Calling jobs need `permissions: actions: write`; without it the cleanup logs a notice and skips. Every skip now logs why.

## [1.36] - 2026-11-21

- setup-rust, setup-bun, setup-nextjs-bun, setup-python, setup-go: a cache input that defaults off on tag and release events, so release builds never restore a cache another ref wrote; an explicit value wins.
- setup-go: golangci-lint's download is checked with gh attestation verify when gh is authenticated (checksum otherwise); the lint cache honours cache: "false"; the prune post-step runs on node24; race-built test binaries skip the 1 s exit sleep.
- release: a tag not reachable from main is refused before any release is created.

## [1.35] - 2026-11-21

- setup-go names the real cause when govulncheck fails: exit 3 means vulnerabilities, anything else means the scan could not run. Repo tooling: act-callers runs the ci.yml self-tests first (with rustup in the runner image) and makes their pass part of the act stamp, removes containers of failed jobs, covers four more caller shapes (race+gorelease, fmt, a module below the root, setup-rust), and exits at once for an already stamped ref; the pre-push hook now covers every file an action executes.

## [1.34] - 2026-11-21

- setup-go run-govulncheck now defaults to "true", so every Go module is scanned unless a caller sets it to "false". The step is skipped with a notice when the module root has no go.mod (a tools-only job, or a go.work-only root, which govulncheck cannot scan). The govulncheck-outcome output is "skipped" in those cases.
- Callers that never set run-govulncheck now get the scan; set run-govulncheck: "false" to keep the old behaviour.

## [1.33] - 2026-11-21

- setup-go gains opt-in run-gorelease, which runs gorelease against the module's latest published version and fails on an incompatible exported-API change that CHANGELOG.md [Unreleased] does not declare (a ### Removed heading or a Breaking: line); a module with no published version is skipped with a notice setup-go cache keys now end the job segment with a '.', so a restore-key prefix for job go no longer matches job go-scan; the first run after upgrading rebuilds its cache.
- The release workflow publishes the annotated tag's message (without its signature block) as the notes, and no longer creates a Release for the floating major tag. HUMANS.md examples point at v1.33 and describe the current repo-ops sweep.

## [1.32] - 2026-11-21

- setup-go's build and module cache keys put the job id before the dependency hash, so a dependency change restores the same job's newest cache instead of whichever job saved last (a release job's cache has no race builds); a job's first run still falls back to any job's cache

## [1.31] - 2026-11-17

- setup-go's default Windows compile skips callers with no Go module or a glob/multi-directory cache-dependency-path, and compiles each module of a root go.work; act-callers pre-push guard runs real downstream callers before an action change ships

## [1.30] - 2026-11-17

- Go CI compiles the Windows build by default; refuse a symlinked .bun-audit-ignore; setup-uv 10.3.3
