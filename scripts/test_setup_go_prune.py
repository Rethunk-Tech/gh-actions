"""setup-go/prune-build-cache.sh keeps entries within two hours of the newest and removes the rest."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path("setup-go/prune-build-cache.sh").resolve()
POST_SCRIPT = Path("setup-go/prune-post/post.js").resolve()


class PruneBuildCache(unittest.TestCase):
    def test_keeps_the_newest_two_hours(self) -> None:
        with tempfile.TemporaryDirectory(prefix="go build ") as root:
            now = int(time.time())
            ages = {
                "ab/new-d": 0,
                "ab/hour-d": 3600,
                "cd/edge-d": 7100,
                "cd/old-d": 7300,
                "ef/week-d": 604800,
            }
            for name, age in ages.items():
                path = Path(root, name)
                path.parent.mkdir(exist_ok=True)
                path.write_text("x")
                os.utime(path, (now - age, now - age))
            subprocess.run(["bash", str(SCRIPT), root], check=True, capture_output=True)
            left = sorted(
                str(p.relative_to(root)) for p in Path(root).rglob("*") if p.is_file()
            )
            self.assertEqual(left, ["ab/hour-d", "ab/new-d", "cd/edge-d"])

    def test_a_missing_cache_is_not_an_error(self) -> None:
        subprocess.run(["bash", str(SCRIPT), "/nonexistent/go-build"], check=True)

    def test_a_partial_find_listing_still_prunes(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            cache = Path(root, "cache")
            cache.mkdir()
            now = int(time.time())
            for name, age in {"a-new": 0, "b-old": 7300, "c-unlisted": 7300}.items():
                path = cache / name
                path.write_text("x")
                os.utime(path, (now - age, now - age))

            bin_dir = Path(root, "bin")
            bin_dir.mkdir()
            find = bin_dir / "find"
            find.write_text(
                "#!/bin/sh\n"
                f'"{shutil.which("stat")}" -c \'%Y %n\' "$1/a-new" "$1/b-old"\n'
                "exit 1\n"
            )
            find.chmod(0o755)
            env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
            subprocess.run(
                ["bash", str(SCRIPT), str(cache)],
                check=True,
                capture_output=True,
                env=env,
            )

            self.assertTrue((cache / "a-new").exists())
            self.assertFalse((cache / "b-old").exists())
            self.assertTrue((cache / "c-unlisted").exists())

    def test_post_step_succeeds_when_prune_script_fails(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            bin_dir = Path(root, "bin")
            bin_dir.mkdir()
            bash = bin_dir / "bash"
            bash.write_text("#!/bin/sh\nexit 17\n")
            bash.chmod(0o755)
            env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
            result = subprocess.run(
                ["node", str(POST_SCRIPT)],
                check=False,
                capture_output=True,
                text=True,
                env=env,
            )

            self.assertEqual(result.returncode, 0)
            self.assertIn(
                "::warning::Go build cache prune failed (status 17); cache saved unpruned",
                result.stdout + result.stderr,
            )

    def test_prune_runs_in_post_before_cache_save(self) -> None:
        action = Path("setup-go/action.yml").read_text()
        cache_at = action.index("- name: Cache Go modules and build cache")
        prune_at = action.index(
            "- name: Prune build cache to the saving job's working set"
        )
        self.assertGreater(prune_at, cache_at)
        nxt = action.find("\n    - name:", prune_at + 1)
        block = action[prune_at:nxt]
        self.assertIn("uses:", block)
        self.assertNotIn("\n      run:", block)
        self.assertNotIn('bash "$GITHUB_ACTION_PATH/prune-build-cache.sh"', action)


if __name__ == "__main__":
    unittest.main()
