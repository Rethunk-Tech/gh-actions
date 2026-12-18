"""Cache steps must not run on events that execute fork code against the base repo's cache."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUARD = "github.event_name != 'pull_request_target' && github.event_name != 'workflow_run'"
ACTIONS = ("setup-bun", "setup-nextjs-bun", "setup-go", "setup-rust")


class CacheTrust(unittest.TestCase):
    def test_every_cache_step_is_guarded_and_keyed_by_arch(self) -> None:
        for action in ACTIONS:
            text = (ROOT / action / "action.yml").read_text()
            steps = re.split(r"^    - name: ", text, flags=re.M)[1:]
            cache = [s for s in steps if "uses: actions/cache" in s and "cache/save" not in s]
            self.assertTrue(cache, action)
            for s in cache:
                with self.subTest(action=action, step=s.splitlines()[0]):
                    self.assertIn(
                        "steps.cache-on.outputs.on == 'true'"
                        if action == "setup-go"
                        else GUARD,
                        s,
                    )
                    self.assertIn("runner.arch", s)

    def test_setup_go_cache_decision_covers_all_cache_steps_and_output(self) -> None:
        text = (ROOT / "setup-go" / "action.yml").read_text()
        decision = (
            "(inputs.cache == 'true' || (inputs.cache == '' && "
            "github.ref_type != 'tag' && github.event_name != 'release')) && " + GUARD
        )
        self.assertIn(f"ON: ${{{{ {decision} }}}}", text)
        self.assertIn("steps.cache-on.outputs.on != 'true' && 'off'", text)
        names = (
            "Delete superseded Go caches after save",
            "Cache Go modules and build cache",
            "Cache Go modules",
            "Record cache save for superseded-entry cleanup",
            "Prune build cache to the saving job's working set",
            "Restore golangci-lint cache",
            "Save golangci-lint cache",
            "Delete superseded golangci-lint caches",
        )
        steps = re.split(r"^    - name: ", text, flags=re.M)[1:]
        for name in names:
            with self.subTest(step=name):
                step = next(s for s in steps if s.splitlines()[0] == name)
                condition = next(line for line in step.splitlines() if line.strip().startswith("if:"))
                self.assertIn("steps.cache-on.outputs.on == 'true'", condition)


if __name__ == "__main__":
    unittest.main()
