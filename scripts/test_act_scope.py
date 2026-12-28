"""act_scope (scripts/act-scope.sh) picks the actions whose self-tests rerun, or says to run them all."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

SCOPE = Path(__file__).resolve().parent / "act-scope.sh"


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


class ActScope(unittest.TestCase):
    def test_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git(repo, "init", "-q")
            for name, body in {"a": "runs: x", "b": "uses: $/a/inner", "c": "runs: y"}.items():
                (repo / name).mkdir()
                (repo / name / "action.yml").write_text(body)
            (repo / ".github").mkdir()
            (repo / ".github" / "ci.yml").write_text("x")
            (repo / "README.md").write_text("x")
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "base")
            base = git(repo, "rev-parse", "HEAD")

            def scope_after(path: str) -> tuple[int, list[str]]:
                git(repo, "reset", "-q", "--hard", base)
                (repo / path).write_text("changed")
                git(repo, "commit", "-qam", "change")
                return self.scope(repo, base)

            # A changed action pulls in the action that uses it through `$/`, and nothing else.
            self.assertEqual(scope_after("a/action.yml"), (0, ["a", "b"]))
            # A root-level doc reaches no action; a shared file may reach every one.
            self.assertEqual(scope_after("README.md"), (0, []))
            self.assertEqual(scope_after(".github/ci.yml")[0], 1)
            # Markdown, descriptions and comments change nothing; heredoc and fixture text do.
            git(repo, "reset", "-q", "--hard", base)
            run = "cat <<EOF\n# data\nEOF\n# note\n"
            files = {
                "a/action.yml": "description: old\nruns:\n  steps:\n    - shell: bash\n      run: |\n"
                + "".join(f"        {line}\n" for line in run.splitlines()),
                "d/s.sh": run,
                "d/p.py": '"""old."""\nx = 1  # note\n',
                ".github/test-fixtures/CHANGELOG.md": "x",
            }
            for path, body in files.items():
                (repo / path).parent.mkdir(parents=True, exist_ok=True)
                (repo / path).write_text(body)
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "files")
            before = git(repo, "rev-parse", "HEAD")

            def after(path: str, old: str, new: str) -> int:
                git(repo, "reset", "-q", "--hard", before)
                (repo / path).write_text((repo / path).read_text().replace(old, new))
                git(repo, "commit", "-qam", "edit")
                code, actions = self.scope(repo, before)
                return 2 if actions else code

            self.assertEqual(after("a/action.yml", "description: old", "description: new"), 0)
            self.assertEqual(after("a/action.yml", "# note", "# other"), 0)
            self.assertEqual(after("a/action.yml", "# data", "# other"), 2)
            self.assertEqual(after("d/s.sh", "# note", "# other"), 0)
            self.assertEqual(after("d/s.sh", "# data", "# other"), 1)
            self.assertEqual(after("d/p.py", "old", "new"), 0)
            self.assertEqual(after("d/p.py", "x = 1", "x = 2"), 1)
            self.assertEqual(after(".github/test-fixtures/CHANGELOG.md", "x", "y"), 1)

            # A base that is not an ancestor of the ref has no usable history.
            git(repo, "checkout", "-q", "--orphan", "other")
            git(repo, "commit", "-qm", "orphan", "--allow-empty")
            self.assertEqual(self.scope(repo, base)[0], 1)

    def scope(self, repo: Path, base: str) -> tuple[int, list[str]]:
        script = f'. "{SCOPE}"; act_scope "{repo}" "{repo}" {base} HEAD'
        run = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
        return run.returncode, sorted(run.stdout.split())


if __name__ == "__main__":
    unittest.main()
