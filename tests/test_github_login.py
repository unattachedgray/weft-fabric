"""The wsecret-backed github.com login: the helper, and when agentsync turns it on."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CODE = """
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("agentsync_login", sys.argv[1])
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("agentsync_login", loader))
loader.exec_module(m)
m.sync_github_login(sys.argv[2] == "dry", True)
print(m.changed, m.problems)
"""


class GithubLoginTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        bindir = self.home / ".local/bin"
        bindir.mkdir(parents=True)
        for tool in ("wsecret", "git-credential-wsecret-github"):
            (bindir / tool).symlink_to(ROOT / "tools" / tool)
        self.env = {"HOME": str(self.home), "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1"}

    def register(self):
        root = self.home / ".config/weft/secrets"
        root.mkdir(parents=True)
        (root / "github.env").write_text("GH_TOKEN=fake-value\n")
        (root / "manifest.json").write_text('{"GH_TOKEN": {"scope": "github"}}')

    def sync(self, mode="real"):
        r = subprocess.run(["python3", "-c", CODE, str(ROOT / "scripts/agentsync"), mode],
                           env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("fake-value", r.stdout + r.stderr)
        return r.stdout

    def config(self):
        return subprocess.run(["git", "config", "--global", "--get-all", "credential.https://github.com.helper"],
                              env=self.env, capture_output=True, text=True).stdout.split()

    def ask(self, host):
        return subprocess.run([str(ROOT / "tools/git-credential-wsecret-github"), "get"], env=self.env, text=True,
                              input=f"protocol=https\nhost={host}\n\n", capture_output=True).stdout

    def test_nothing_happens_without_a_registered_token(self):
        self.assertIn("[] []", self.sync())
        self.assertEqual(self.config(), [])

    def test_registered_token_becomes_the_login_once(self):
        self.register()
        self.assertIn("WOULD let git log in", self.sync("dry"))
        self.assertEqual(self.config(), [])
        self.assertIn("git logs in to github.com", self.sync())
        self.assertEqual(self.config(), [str(self.home / ".local/bin/git-credential-wsecret-github")])
        self.assertIn("[] []", self.sync())

    def test_an_existing_login_is_left_alone(self):
        self.register()
        own = "!printf 'username=u\\npassword=p\\n'"
        subprocess.run(["git", "config", "--global", "credential.helper", own], env=self.env, check=True)
        self.assertIn("[] []", self.sync())
        self.assertEqual(self.config(), [])

    def test_the_token_is_only_given_to_github(self):
        self.register()
        self.assertIn("password=fake-value", self.ask("github.com"))
        self.assertEqual(self.ask("example.com"), "")


if __name__ == "__main__":
    unittest.main()
