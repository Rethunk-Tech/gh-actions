#!/usr/bin/env python3
"""Fail if a tag's GitHub Release is dropped or the floating major lands on an older tag.

GitHub keeps one pending run per concurrency group, so putting every tag in
`${{ github.workflow }}` drops a middle tag's Release. The move-major job
serializes on that shared group; a per-ref group there lets two moves run at
once, and the older job's fetch-depth-0 checkout can omit the newer tag and
overwrite vN last.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
SHARED_GROUP = "${{ github.workflow }}"


def top_level_concurrency_group(text: str) -> str | None:
    match = re.search(r"^concurrency:\n  group: (.+)$", text, re.M)
    return match.group(1).strip() if match else None


def job_concurrency_group(text: str, job: str) -> str | None:
    match = re.search(
        rf"^  {re.escape(job)}:\n(?:    .+\n)*    concurrency:\n(?:      #.*\n)*      group: (.+)$",
        text,
        re.M,
    )
    return match.group(1).strip() if match else None


class ReleaseMajorTagRace(unittest.TestCase):
    def test_overlapping_jobs_leave_vN_on_newest(self) -> None:
        text = WORKFLOW.read_text()
        self.assertNotEqual(top_level_concurrency_group(text), SHARED_GROUP)
        self.assertNotEqual(job_concurrency_group(text, "release"), SHARED_GROUP)
        self.assertEqual(job_concurrency_group(text, "move-major"), SHARED_GROUP)

    def test_release_is_gated_on_main_ancestry(self) -> None:
        text = WORKFLOW.read_text()
        gate = re.compile(
            r'if ! git merge-base --is-ancestor "\$TAG\^\{commit\}" origin/main; then\n(?:.*\n)*?\s+exit 1\n\s+fi'
        )
        gates = [m.start() for m in gate.finditer(text)]
        self.assertEqual(len(gates), 2, "release and move-major each need a negated ancestry gate that exits 1")
        self.assertLess(gates[0], text.index("gh release create"))
        self.assertLess(gates[1], text.index("push --force"))


if __name__ == "__main__":
    unittest.main()
