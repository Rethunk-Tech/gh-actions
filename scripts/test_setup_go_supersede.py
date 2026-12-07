"""setup-go/supersede-caches.sh deletes only this ref's older same-prefix entries, and only after a save."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path("setup-go/supersede-caches.sh").resolve()
PREFIX = "setup-go-Linux-X64-go1.26.5-test."
NEW = PREFIX + "new"

# Fake gh: a list call prints $LISTING, a DELETE logs its id; $LIST_FAIL makes the list fail like a 403.
FAKE_GH = """#!/usr/bin/env bash
case "$*" in
  *DELETE*) echo "${@: -1}" >> "$GH_LOG" ;;
  *) [ -n "${LIST_FAIL:-}" ] && { echo "HTTP 403" >&2; exit 1; }; printf '%b' "$LISTING" ;;
esac
"""


def run(listing: str, key: str = NEW, hit: str = "", fail: bool = False) -> tuple[str, str]:
    with tempfile.TemporaryDirectory() as d:
        gh = Path(d, "gh")
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        log = Path(d, "log")
        env = {
            **os.environ,
            "PATH": f"{d}:{os.environ['PATH']}",
            "GH_TOKEN": "t",
            "GITHUB_REPOSITORY": "o/r",
            "GITHUB_REF": "refs/heads/main",
            "GH_LOG": str(log),
            "LISTING": listing,
        }
        if fail:
            env["LIST_FAIL"] = "1"
        out = subprocess.run(
            ["bash", str(SCRIPT), key, PREFIX, hit],
            env=env, capture_output=True, text=True, check=True,
        )
        return (log.read_text() if log.exists() else ""), out.stdout


class SupersedeCaches(unittest.TestCase):
    def test_deletes_older_keeps_new_and_other_prefixes(self) -> None:
        deleted, _ = run(f"1\\t{PREFIX}old\\n2\\t{NEW}\\n3\\tsetup-go-Linux-X64-go1.26.5-other.x\\n")
        self.assertEqual(deleted.split(), ["repos/o/r/actions/caches/1"])

    def test_other_cache_key_suffix_is_left_alone(self) -> None:
        mine, other = PREFIX + "h2-daily", PREFIX + "h1-weekly"
        deleted, _ = run(f"1\\t{PREFIX}h1-daily\\n2\\t{other}\\n3\\t{mine}\\n4\\t{PREFIX}h0\\n", key=mine)
        self.assertEqual(deleted.split(), ["repos/o/r/actions/caches/1"])

    def test_cache_hit_or_unsaved_key_deletes_nothing(self) -> None:
        self.assertEqual(run(f"1\\t{PREFIX}old\\n", hit="true")[0], "")
        self.assertEqual(run(f"1\\t{PREFIX}old\\n")[0], "")

    def test_every_early_exit_says_why(self) -> None:
        self.assertIn("no cache key", run("", key="")[1])
        self.assertIn("exact cache hit", run("", hit="true")[1])
        self.assertIn("not listed", run(f"1\\t{PREFIX}old\\n")[1])

    def test_list_failure_is_a_notice_not_a_failure(self) -> None:
        deleted, out = run("", fail=True)
        self.assertEqual(deleted, "")
        self.assertIn("actions: write", out)

    def test_action_wires_post_cleanup_before_cache_and_lint_after_save(self) -> None:
        action = Path("setup-go/action.yml").read_text()
        post = action.index("- name: Delete superseded Go caches after save")
        self.assertLess(post, action.index("- name: Cache Go modules and build cache"))
        self.assertNotIn("steps.go-cache.outputs.cache-primary-key", action)  # actions/cache has no such output
        self.assertGreater(
            action.index("- name: Delete superseded golangci-lint caches"),
            action.index("- name: Save golangci-lint cache"),
        )


if __name__ == "__main__":
    unittest.main()
