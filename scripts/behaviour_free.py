"""Exit 0 when PATH behaves the same at BASE and REF: REPO BASE REF PATH. Anything unprovable exits 1."""

from __future__ import annotations

import ast
import json
import subprocess
import sys


def out(cmd: list[str], text: str | None = None) -> str:
    return subprocess.run(cmd, input=text, capture_output=True, text=True, check=True).stdout


def parsed(script: str) -> list[str]:
    """bash's own reprint, never executing: comments vanish, heredocs and strings survive."""
    return [line for line in out(["bash", "--pretty-print"], script).split("\n") if line.strip()]


def shell(script: str) -> str:
    """The script without the lines bash proves are comments."""
    lines = script.split("\n")
    try:
        want = parsed(script)
    except subprocess.CalledProcessError:
        return script
    # Bottom up, so a removal leaves the indexes still to visit alone.
    for i in range(len(lines) - 1, -1, -1):
        line = lines[i].strip()
        # GitHub expands ${{ }} even in a comment, and a shellcheck directive steers lint.
        if not line.startswith("#") or line.startswith("#!") or "${{" in line or "shellcheck" in line:
            continue
        rest = lines[:i] + lines[i + 1 :]
        try:
            if parsed("\n".join(rest)) == want:
                lines = rest
        except subprocess.CalledProcessError:
            pass
    return "\n".join(lines)


def strip_runs(node: object, action: bool) -> None:
    if isinstance(node, list):
        for item in node:
            strip_runs(item, action)
    elif isinstance(node, dict):
        # A workflow step with no shell may be pwsh; a composite step always names one.
        if isinstance(node.get("run"), str) and node.get("shell") in ("bash", "sh"):
            node["run"] = shell(node["run"])
        for value in node.values():
            strip_runs(value, action)


def yml(text: str, action: bool) -> str:
    doc = json.loads(out(["yq", "-o=json", "."], text))
    if action:
        described = [doc, *(doc.get("inputs") or {}).values(), *(doc.get("outputs") or {}).values()]
        for node in described:
            if "${{" not in str(node.get("description", "")):
                node.pop("description", None)
    strip_runs(doc, action)
    return json.dumps(doc, sort_keys=True)


def python(text: str) -> str:
    tree = ast.parse(text)
    if "__doc__" not in text and "doctest" not in text:
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if ast.get_docstring(node, clean=False) is not None:
                    node.body[0] = ast.Pass()
    shebang = text.split("\n", 1)[0] if text.startswith("#!") else ""
    return shebang + ast.dump(tree)


def behaviour_free(repo: str, base: str, ref: str, path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    # The fixtures' CHANGELOG.md files are inputs to the gorelease fixture gates.
    if name.endswith(".md"):
        return not path.startswith(".github/test-fixtures/")
    if not name.endswith((".yml", ".yaml", ".sh", ".py")):
        return False
    git = ["git", "-C", repo]
    try:
        # An added, deleted or chmodded file is a change whatever it says.
        old_mode, new_mode = (out([*git, "ls-tree", rev, "--", path]).split()[:1] for rev in (base, ref))
        if not old_mode or old_mode != new_mode:
            return False
        old, new = (out([*git, "show", f"{rev}:{path}"]) for rev in (base, ref))
        if name.endswith(".sh"):
            return shell(old) == shell(new)
        if name.endswith(".py"):
            return python(old) == python(new)
        action = name in ("action.yml", "action.yaml")
        return yml(old, action) == yml(new, action)
    except (subprocess.CalledProcessError, OSError, SyntaxError, ValueError, AttributeError):
        return False


if __name__ == "__main__":
    sys.exit(0 if behaviour_free(*sys.argv[1:5]) else 1)
