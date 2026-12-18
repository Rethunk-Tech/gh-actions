"""Path writes and ::error:: payloads must not carry raw CR/LF/% into workflow commands."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "scripts" / "github-workflow-io.sh"

ENCODE_CASES = (
    ("plain", "plain"),
    ("a%b", "a%25b"),
    ("a\nb%", "a%0Ab%25"),
    ("a\rb", "a%0Db"),
    ("%0A::add-path::/tmp/evil", "%250A::add-path::/tmp/evil"),
)

INTERPOLATED_ERROR = (
    Path("setup-bun/action.yml"),
    Path("setup-nextjs-bun/action.yml"),
    Path("setup-go/action.yml"),
    Path("setup-rust/action.yml"),
)

PATH_WRITES = (
    (
        Path("setup-bun/action.yml"),
        "working-directory",
        "path=$WORKING_DIRECTORY/package.json",
    ),
    (
        Path("setup-nextjs-bun/action.yml"),
        "working-directory",
        "path=$WORKING_DIRECTORY/package.json",
    ),
    (
        Path("setup-nextjs-bun/action.yml"),
        "next-app-directory",
        "NEXT_APP_DIR=${NEXT_APP_DIR}",
    ),
    (Path("setup-go/action.yml"), "go-version-file", 'dir=$(dirname "$path")'),
    (
        Path("setup-bun/action.yml"),
        "playwright-version",
        "version=$version",
    ),
    (
        Path("setup-nextjs-bun/action.yml"),
        "playwright-version",
        "version=$version",
    ),
)


def run_helper(
    *args: str, extra: str = "", env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "bash",
            "-c",
            f'. "{HELPER}"\n{extra}',
            "github-workflow-io",
            *args,
        ],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )


class GithubWorkflowIo(unittest.TestCase):
    def test_encode_matches_annotation_order(self) -> None:
        for raw, want in ENCODE_CASES:
            with self.subTest(raw=raw):
                proc = run_helper(raw, extra='github_encode "$1"; echo')
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout.rstrip("\n"), want)

    def test_github_encode_matches_audit_bun_annotation(self) -> None:
        if shutil.which("bun") is None:
            self.skipTest("bun not on PATH")
        audit = ROOT / "audit-bun" / "audit.ts"
        specifier = json.dumps(str(audit))
        for raw, _want in ENCODE_CASES:
            with self.subTest(raw=raw):
                bash = run_helper(raw, extra='github_encode "$1"; echo')
                self.assertEqual(bash.returncode, 0, bash.stderr)
                bun = subprocess.run(
                    [
                        "bun",
                        "-e",
                        f'import {{ annotation }} from {specifier}; process.stdout.write(annotation("error", process.env.MSG ?? ""));',
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                    env={**os.environ, "MSG": raw},
                )
                self.assertEqual(bun.returncode, 0, bun.stderr)
                self.assertEqual(
                    bun.stdout.removeprefix("::error::"),
                    bash.stdout.rstrip("\n"),
                )

    def test_require_single_line_rejects_cr_lf(self) -> None:
        for raw in ("a\nb", "a\rb"):
            with self.subTest(raw=raw):
                proc = run_helper(
                    "working-directory",
                    raw,
                    extra='github_require_single_line "$1" "$2"',
                )
                self.assertEqual(proc.returncode, 1)
                self.assertIn(
                    "::error::working-directory contains a carriage return or newline",
                    proc.stderr,
                )
                self.assertNotIn("::add-path::", proc.stderr)
                self.assertNotIn(raw, proc.stderr)

    def test_require_single_line_accepts_a_path(self) -> None:
        proc = run_helper(
            "working-directory",
            "apps/web",
            extra='github_require_single_line "$1" "$2"',
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_gate_row_writes_each_result(self) -> None:
        cases = (
            ("false", "success", "disabled", "— not run"),
            ("true", "skipped", "skipped", "— skipped"),
            ("true", "failure", "failed", "❌ fail"),
            ("true", "success", "passed", "✅ pass"),
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            summary = Path(temp_dir) / "summary"
            summary.touch()
            env = {**os.environ, "GITHUB_STEP_SUMMARY": str(summary)}
            for enabled, outcome, label, _ in cases:
                with self.subTest(label=label):
                    proc = run_helper(
                        enabled,
                        outcome,
                        label,
                        extra='github_gate_row "$1" "$2" "$3"',
                        env=env,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(
                summary.read_text(),
                "".join(
                    f"| {label} | {result} |\n"
                    for _, _, label, result in cases
                ),
            )

    def test_gate_fail_returns_nonzero_only_for_failure(self) -> None:
        for outcomes, want in ((("success", "skipped"), 0), (("success", "failure"), 1)):
            with self.subTest(outcomes=outcomes):
                proc = run_helper(*outcomes, extra='github_gate_fail "$@"')
                self.assertEqual(proc.returncode, want, proc.stderr)

    def test_require_token_accepts_versions(self) -> None:
        for raw in ("v2.16.0", "latest"):
            with self.subTest(raw=raw):
                proc = run_helper(
                    "lint-version",
                    raw,
                    extra='github_require_token "$1" "$2"',
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_require_token_rejects_invalid_values_with_encoded_errors(self) -> None:
        cases = (
            ("a/b", "a/b"),
            ("v1 2", "v1 2"),
            ("x@y", "x@y"),
            ("a'b", "a'b"),
            ('a"b', 'a"b'),
            ("a\nb", "a%0Ab"),
        )
        for raw, encoded in cases:
            with self.subTest(raw=raw):
                proc = run_helper(
                    "govulncheck-version",
                    raw,
                    extra='github_require_token "$1" "$2"',
                )
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(
                    proc.stderr,
                    "::error::govulncheck-version must not contain /, whitespace, @, "
                    f"or quotes (got '{encoded}')\n",
                )

    def test_interpolated_error_lines_run_through_github_encode(self) -> None:
        for path in INTERPOLATED_ERROR:
            text = path.read_text()
            with self.subTest(path=str(path)):
                self.assertIn("github_encode", text)
                self.assertNotRegex(
                    text,
                    r'echo "::error::\$[A-Za-z_]',
                )

    def test_path_env_writes_reject_cr_lf_first(self) -> None:
        for path, name, write in PATH_WRITES:
            text = path.read_text()
            with self.subTest(path=str(path), name=name):
                self.assertIn(f"github_require_single_line {name} ", text)
                require_at = text.index(f"github_require_single_line {name} ")
                write_at = text.index(write)
                self.assertLess(require_at, write_at)
