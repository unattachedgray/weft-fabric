from __future__ import annotations

import importlib.machinery
import importlib.util
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
DEAL = ROOT / "plugins" / "design-taste" / "skills" / "design-taste-frontend" / "scripts" / "deal"


def load_script(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class SandboxCompatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agentsync = load_script("agentsync_sandbox_test", ROOT / "scripts" / "agentsync")

    def test_deal_tolerates_read_only_state_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            ro = Path(tmp) / "ro-state"
            ro.mkdir()
            ro.chmod(stat.S_IRUSR | stat.S_IXUSR)
            try:
                env = {**os.environ, "XDG_STATE_HOME": str(ro)}
                res = subprocess.run(
                    [sys.executable, str(DEAL), "analytics dashboard", "--mode", "operate", "--seed", "1"],
                    capture_output=True, text=True, env=env,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertIn("palette:", res.stdout)
                self.assertIn("could not write deal history", res.stderr)

                keep = subprocess.run(
                    [sys.executable, str(DEAL), "keep", "laboratory-glass"],
                    capture_output=True, text=True, env=env,
                )
                self.assertNotEqual(keep.returncode, 0)
                self.assertNotIn("Traceback", keep.stderr)
                self.assertIn("could not write deal history", keep.stderr)
            finally:
                ro.chmod(stat.S_IRWXU)

    def test_report_unmanaged_skills_notes_foreign_only(self):
        a = self.agentsync
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / ".system").mkdir()
            (d / "managed-skill").mkdir()
            (d / "foreign-skill").mkdir()
            a.notes.clear()
            a.report_unmanaged_skills(d, {"managed-skill"}, "codex")
            self.assertEqual(a.notes, ["codex: unmanaged skill(s) outside weft-fabric: foreign-skill"])
            self.assertTrue((d / "foreign-skill").exists())
        a.notes.clear()


if __name__ == "__main__":
    unittest.main()
