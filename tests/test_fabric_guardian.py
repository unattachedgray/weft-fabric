"""The guardian against real commits that break the fabric, in a throwaway home and origin."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "core.hooksPath=/dev/null", *args], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


class GuardianTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name).resolve()
        self.home, self.author, self.origin = base / "home", base / "author", base / "origin.git"
        self.repo = self.home / "dev" / "weft-fabric"
        (self.home / ".codex").mkdir(parents=True)
        self.author.mkdir()
        names = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-co", "--exclude-standard"],
                               capture_output=True, text=True, check=True).stdout.splitlines()
        for name in names:
            if (ROOT / name).is_file() and not name.startswith(("plugins/", "tests/")):
                (self.author / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / name, self.author / name)
        git(self.author, "init", "-q", "-b", "main")
        git(self.author, "add", "-A")
        git(self.author, "commit", "-qm", "good")
        subprocess.run(["git", "clone", "-q", "--bare", str(self.author), str(self.origin)], check=True)
        git(self.author, "remote", "add", "origin", str(self.origin))
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.repo)], check=True)
        self.env = {**os.environ, "HOME": str(self.home), "PATH": "/usr/bin:/bin", "WEFT_GUARDIAN_NO_TASK": "1"}
        for name in ("CODEX_HOME", "CLAUDE_CONFIG_DIR"):
            self.env.pop(name, None)
        self.call("install", "--repo", str(self.repo), script=self.repo / "scripts" / "fabric-guardian")
        self.launch = self.home / ".local" / "lib" / "weft-fabric" / "launch"
        r = self.update()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.good = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(self.state()["last_good"], self.good)

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, *args: str, script: Path) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(script), *args], env=self.env, capture_output=True, text=True)

    def update(self) -> subprocess.CompletedProcess:
        return subprocess.run([str(self.launch), "run", "--repo", str(self.repo)],
                              env=self.env, capture_output=True, text=True, timeout=300)

    def state(self) -> dict:
        return json.loads((self.home / ".local/state/weft/guardian.json").read_text())

    def push(self, name: str, old: str, new: str) -> str:
        path = self.author / name
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1))
        git(self.author, "commit", "-qam", f"change {name}")
        git(self.author, "push", "-q", "origin", "main")
        return git(self.author, "rev-parse", "HEAD")

    def assert_kept(self, r: subprocess.CompletedProcess, bad: str, word: str):
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.good)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        state = self.state()
        self.assertEqual(state["held"]["commit"], bad)
        self.assertIn(word, state["held"]["reason"])
        self.assertNotIn("pending", state)
        self.assertFalse((self.home / ".local/state/weft/guardian-saved").exists())

    def test_good_update_then_syntax_error_then_fix(self):
        good = self.push("README.md", "# Weft Fabric", "# Weft Fabric ")
        self.assertEqual(self.update().returncode, 0)
        self.good = good
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), good)
        bad = self.push("tools/wagent", "def main() -> int:", "def main( -> int:")
        self.assert_kept(self.update(), bad, "tools/wagent")
        again = self.update()                     # not retried, not an error, still reported as held
        self.assertEqual(again.returncode, 0)
        self.assertIn("was rejected", again.stdout)
        fixed = self.push("tools/wagent", "def main( -> int:", "def main() -> int:")
        self.assertEqual(self.update().returncode, 0)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), fixed)
        self.assertIsNone(self.state()["held"])

    def test_guard_that_refuses_everything_is_not_taken(self):
        bad = self.push("scripts/guard-bash-check", "    if SUDO.search(bare):",
                        '    return {"decision": "deny", "reason": "oops"}\n    if SUDO.search(bare):')
        self.assert_kept(self.update(), bad, "guard")

    def test_guard_that_stops_nothing_is_not_taken(self):
        bad = self.push("scripts/guard-bash-check", "    if SUDO.search(bare):",
                        "    return {}\n    if SUDO.search(bare):")
        self.assert_kept(self.update(), bad, "guard")

    def test_failure_only_seen_while_applying_rolls_back_and_mends_configs(self):
        """agentsync passes its check, then wrecks a config file and dies while applying."""
        hooks = self.home / ".codex" / "hooks.json"
        before = hooks.read_text()
        self.assertIn("guard-bash", before)
        bad = self.push("scripts/agentsync", "    arm_hook(args.dry_run)\n",
                        "    if not args.dry_run:\n"
                        "        (Path.home() / '.codex' / 'hooks.json').write_text('{ broken')\n"
                        "        raise RuntimeError('boom')\n    arm_hook(args.dry_run)\n")
        self.assert_kept(self.update(), bad, "boom")
        self.assertEqual(hooks.read_text(), before)

    def test_commit_that_breaks_fetching_is_undone(self):
        bad = self.push("scripts/agentsync", "    arm_hook(args.dry_run)\n",
                        "    if not args.dry_run:\n        run(['git', '-C', str(REPO), 'config', "
                        "'url./nowhere.insteadOf', '/'])\n    arm_hook(args.dry_run)\n")
        r = self.update()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.good)
        self.assertIn("fetch", self.state()["held"]["reason"])
        self.assertEqual(self.state()["held"]["commit"], bad)
        # The way back to a fix has to be open again too.
        self.assertEqual(subprocess.run(["git", "-C", str(self.repo), "ls-remote", "origin", "HEAD"],
                                        env=self.env, capture_output=True).returncode, 0)

    def test_interrupted_update_returns_and_gives_up_after_two(self):
        new = self.push("README.md", "# Weft Fabric", "# Weft Fabric ")
        path = self.home / ".local/state/weft/guardian.json"
        for count in (1, 2):
            git(self.repo, "fetch", "-q")
            git(self.repo, "reset", "-q", "--keep", self.good)
            git(self.repo, "merge", "-q", "--ff-only", new)
            state = self.state()
            state["pending"] = {"from": self.good, "to": new, "at": 0}
            state.setdefault("interrupted", {})[new] = count - 1
            path.write_text(json.dumps(state))
            r = self.update()
            self.assertIn("interrupted", r.stdout)
            # Once may be a power cut, so the commit gets a second chance. Twice is the commit.
            self.assertEqual(git(self.repo, "rev-parse", "HEAD"), new if count == 1 else self.good)
            self.assertNotIn("pending", self.state())

    def test_unpublished_work_is_never_reset(self):
        self.push("README.md", "# Weft Fabric", "# Weft Fabric ")
        (self.repo / "README.md").write_text("mine\n")
        self.assertEqual(self.update().returncode, 0)
        self.assertEqual((self.repo / "README.md").read_text(), "mine\n")
        git(self.repo, "commit", "-qam", "local")
        mine = git(self.repo, "rev-parse", "HEAD")
        (self.repo / "tools" / "wagent").write_text("#!/usr/bin/env python3\ndef (\n")
        git(self.repo, "commit", "-qam", "local and broken")
        broken = git(self.repo, "rev-parse", "HEAD")
        r = self.update()
        self.assertEqual(r.returncode, 1)
        self.assertIn("not healthy", r.stderr)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), broken)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD~1"), mine)

    def test_offline_changes_nothing_and_is_no_error(self):
        shutil.move(str(self.origin), str(self.origin) + ".away")
        r = self.update()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("no update check", r.stdout)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.good)

    def test_broken_installed_copy_falls_back_to_the_previous_one(self):
        (self.launch.parent / "guardian").write_text("def (\n")
        self.assertEqual(self.update().returncode, 0)

    def test_plain_agentsync_goes_through_the_guardian_and_the_sensor_reports_held(self):
        bad = self.push("tools/wagent", "def main() -> int:", "def main( -> int:")
        sync = self.repo / "scripts" / "agentsync"
        self.assertEqual(self.call("--quiet", script=sync).returncode, 1)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.good)
        report = json.loads(self.call("--check", "--json", script=sync).stdout)
        self.assertEqual(report["guardian"]["held"]["commit"], bad)


class PrePushTests(unittest.TestCase):
    def test_this_tree_passes_its_own_static_check(self):
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "fabric-guardian"), "check", "--repo", str(ROOT)],
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
