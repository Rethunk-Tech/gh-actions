"""Exercise the actual gorelease step with measured reports and lookup failures."""

import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
ACTION = (ROOT / "setup-go/action.yml").read_text()
STEP = textwrap.dedent(
    ACTION.split("    - name: gorelease\n", 1)[1]
    .split("      run: |\n", 1)[1]
    .split("\n    # Writes a plain pass/fail", 1)[0]
)


class GoreleaseStepTest(unittest.TestCase):
    def test_reports_and_failures(self):
        cases = (
            ("gorelease: could not find base version\n", 1, 0, True),
            ("# summary\nInferred base version: none\nSuggested version: v0.1.0\n", 0, 0, True),
            ("gorelease: go: module example: git ls-remote: Repository not found\n", 1, 1, False),
            ("gorelease: network unavailable\n", 1, 1, False),
            ("Inferred base version: none\ngorelease: network unavailable\n", 1, 1, False),
            ("Inferred base version: none\n## incompatible changes\n", 0, 1, False),
        )
        with tempfile.TemporaryDirectory() as tmp:
            fake_go = Path(tmp, "go")
            fake_go.write_text('#!/bin/sh\nprintf "%s" "$REPORT"\nexit "$GO_STATUS"\n')
            fake_go.chmod(0o755)
            for report, status, expected, skipped in cases:
                with self.subTest(report=report):
                    env = os.environ | {
                        "PATH": f"{tmp}:{os.environ['PATH']}",
                        "GITHUB_ACTION_PATH": str(ROOT / "setup-go"),
                        "GORELEASE_VERSION": "latest",
                        "REPORT": report,
                        "GO_STATUS": str(status),
                    }
                    result = subprocess.run(
                        ["bash", "-e", "-o", "pipefail", "-c", STEP],
                        cwd=tmp,
                        env=env,
                        text=True,
                        capture_output=True,
                        check=False,
                    )
                    self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                    self.assertEqual("gorelease skipped:" in result.stdout, skipped)


if __name__ == "__main__":
    unittest.main()
