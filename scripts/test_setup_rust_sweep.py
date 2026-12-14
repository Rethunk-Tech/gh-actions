import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ACTION = ROOT / "setup-rust" / "sweep-post"


class RustSweepTest(unittest.TestCase):
    def test_used_and_stale_units_and_no_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "target"
            for name in ("used", "stale"):
                crate = root / name
                (crate / "src").mkdir(parents=True)
                (crate / "Cargo.toml").write_text(
                    f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n'
                )
                (crate / "src/lib.rs").write_text("pub fn value() -> u8 { 1 }\n")
                subprocess.run(
                    ["cargo", "build", "--offline", "--manifest-path", str(crate / "Cargo.toml")],
                    check=True,
                    env={**os.environ, "CARGO_TARGET_DIR": str(target), "CARGO_INCREMENTAL": "0"},
                    capture_output=True,
                )
            for item in target.rglob("*"):
                os.utime(item, (1_000_000_000, 1_000_000_000))

            stale = list((target / "debug").rglob("libstale-*.rlib"))
            used = list((target / "debug").rglob("libused-*.rlib"))
            self.assertTrue(stale, f"stale artifact missing before sweep: {list(target.rglob('*'))}")
            self.assertTrue(used, "used artifact missing before sweep")
            state = root / "state"
            state.touch()
            env = {**os.environ, "GITHUB_STATE": str(state), "SETUP_RUST_TARGET_DIR": str(target)}
            subprocess.run(["node", str(ACTION / "main.js")], env=env, check=True)
            post_env = {**env}
            for line in state.read_text().splitlines():
                key, value = line.split("=", 1)
                post_env[f"STATE_{key}"] = value
            subprocess.run(["node", str(ACTION / "post.js")], env=post_env, check=True)
            self.assertTrue(stale[0].exists(), "no cargo invocation must leave the cache intact")
            self.assertTrue(used[0].exists())

            subprocess.run(
                ["cargo", "build", "--offline", "--manifest-path", str(root / "used/Cargo.toml")],
                check=True,
                env={**os.environ, "CARGO_TARGET_DIR": str(target), "CARGO_INCREMENTAL": "0"},
                capture_output=True,
            )
            subprocess.run(["node", str(ACTION / "post.js")], env=post_env, check=True)
            self.assertFalse(stale[0].exists(), "stale unit must be removed")
            self.assertTrue(used[0].exists(), "freshly reused unit must be retained")

    def test_a_reused_dependency_survives(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {**os.environ, "CARGO_TARGET_DIR": str(root / "target"), "CARGO_INCREMENTAL": "0"}
            for name, deps in (("dep", ""), ("app", 'dep = { path = "../dep" }\n')):
                (root / name / "src").mkdir(parents=True)
                (root / name / "Cargo.toml").write_text(
                    f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n[dependencies]\n{deps}'
                )
                (root / name / "src/lib.rs").write_text("pub fn v() -> u8 { 1 }\n")
            build = ["cargo", "build", "--offline", "--manifest-path", str(root / "app/Cargo.toml")]
            subprocess.run(build, check=True, env=env, capture_output=True)
            dep = list((root / "target/debug").rglob("libdep-*.rlib"))
            self.assertTrue(dep)
            state = root / "state"
            state.touch()
            senv = {**os.environ, "GITHUB_STATE": str(state), "SETUP_RUST_TARGET_DIR": str(root / "target")}
            subprocess.run(["node", str(ACTION / "main.js")], env=senv, check=True)
            (root / "app/src/lib.rs").write_text("pub fn v() -> u8 { 2 }\n")
            subprocess.run(build, check=True, env=env, capture_output=True)
            for line in state.read_text().splitlines():
                key, value = line.split("=", 1)
                senv[f"STATE_{key}"] = value
            subprocess.run(["node", str(ACTION / "post.js")], env=senv, check=True)
            self.assertTrue(dep[0].exists(), "a dependency cargo found fresh must be kept")

    def test_sweep_is_registered_after_cache(self):
        action = (ROOT / "setup-rust/action.yml").read_text()
        self.assertLess(action.index("id: cargo-cache"), action.index("uses: $/setup-rust/sweep-post"))


if __name__ == "__main__":
    unittest.main()
