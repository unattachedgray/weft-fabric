from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class WtaskOfflineTest(unittest.TestCase):
    """The owner host and the standby do not answer: writes queue, reads come from the local copy."""

    def test_queue_and_local_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, bin_dir = Path(tmp, "home"), Path(tmp, "bin")
            bin_dir.mkdir()
            (bin_dir / "ssh").write_text("#!/bin/sh\nexit 255\n")
            (bin_dir / "ssh").chmod(0o755)
            for name in ("wtask", "wnote", "wrecall"):
                (bin_dir / name).symlink_to(ROOT / "tools" / "wtask")
            rep = home / ".local/share/weft/replica"
            (rep / "weftbase/default/wiki").mkdir(parents=True)
            (rep / "weftbase/default/wiki/farm.md").write_text("wfarm regroup notes\n")
            (rep / "copied.json").write_text(json.dumps({"copied_at": 1797600000}))
            (rep / "tasks.json").write_text(json.dumps({"tasks": [
                {"id": "t1", "title": "open one", "status": "open", "priority": "low"},
                {"id": "t2", "title": "closed", "status": "done", "priority": "low"}]}))
            (rep / "wrecall-brief.py").write_text(
                "import os,sys;print('BRIEF', os.environ['WEFTBASE_ROOT'].endswith('replica/weftbase'), sys.argv[1:])\n")
            env = dict(os.environ, HOME=str(home), PATH=f"{bin_dir}:{os.environ['PATH']}",
                       WEFT_OWNER_HOST="owner", WEFT_STANDBY_HOST="standby", XDG_STATE_HOME=str(home / "state"))

            def run(*argv, stdin=None):
                return subprocess.run([str(bin_dir / argv[0]), *argv[1:]], env=env, input=stdin,
                                      capture_output=True, text=True, timeout=60)

            res = run("wnote", "slug", stdin="body text")
            self.assertEqual(res.returncode, 0, res.stderr)
            items = list((home / "state/weft/outbox").glob("*.json"))
            self.assertEqual(len(items), 1)
            self.assertEqual(json.loads(items[0].read_text())["argv"][-1], "slug")
            self.assertEqual(run("wtask", "add", "x").returncode, 0)
            self.assertIn("2 queued", run("wtask", "outbox").stdout)
            brief = run("wtask", "brief")
            self.assertIn("WEFT_TASKS 1 active (local copy", brief.stdout)
            recall = run("wrecall", "wfarm")
            self.assertIn("BRIEF True ['wfarm']", recall.stdout)
            self.assertEqual(run("wrecall", "--me", "x").returncode, 255)
            self.assertEqual(run("wtask", "outbox", "flush").returncode, 1)


if __name__ == "__main__":
    unittest.main()
