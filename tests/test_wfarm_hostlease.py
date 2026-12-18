from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WFARM = str(ROOT / "tools" / "wfarm")
HOSTLEASE = str(ROOT / "tools" / "hostlease")


class WfarmTest(unittest.TestCase):
    """Two local 'hosts' with separate dirs exercise the queue, retries and the summary without ssh."""

    def test_local_hosts_queue_retry_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp, "a"), Path(tmp, "b")
            a.mkdir()
            b.mkdir()
            spec = {
                "name": "t", "poll_s": 5, "retries": 1,
                "hosts": {"a": {"local": True, "slots": 2, "dir": str(a)},
                          "b": {"local": True, "slots": 1, "dir": str(b)}},
                "jobs": [f"echo $WFARM_HOST > out-{i}.txt" for i in range(4)] + ["echo nope; exit 5"],
            }
            Path(a, "spec.json").write_text(json.dumps(spec))
            env = dict(os.environ, HOME=tmp)  # no clim offline verdict under this HOME
            res = subprocess.run([sys.executable, WFARM, "run", "spec.json"], cwd=a, env=env,
                                 capture_output=True, text=True, timeout=120)
            self.assertEqual(res.returncode, 1, res.stderr)
            out = json.loads(res.stdout)
            self.assertEqual(out["counts"], {"done": 4, "failed": 1})
            self.assertEqual(sorted(out["failed"][0]["tried"]), ["a", "b"])
            self.assertEqual(out["failed"][0]["tail"], ["nope"])
            outputs = list(a.glob("out-*.txt")) + list(b.glob("out-*.txt"))
            self.assertEqual(len(outputs), 4)
            status = subprocess.run([sys.executable, WFARM, "status", "t"], cwd=a, env=env,
                                    capture_output=True, text=True, timeout=30)
            self.assertTrue(json.loads(status.stdout)["finished"])

    def test_bad_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "s.json").write_text(json.dumps({"name": "x", "hosts": {}, "jobs": []}))
            res = subprocess.run([sys.executable, WFARM, "run", "s.json"], cwd=tmp,
                                 capture_output=True, text=True, timeout=30)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("no jobs", res.stderr)


class HostleaseTest(unittest.TestCase):
    """Without systemd both commands run the command unchanged and keep its exit code."""

    def run_tool(self, *args):
        env = dict(os.environ, HOSTLEASE_NO_SYSTEMD="1")
        with tempfile.TemporaryDirectory() as tmp:
            env["XDG_STATE_HOME"] = tmp
            return subprocess.run([sys.executable, HOSTLEASE, *args], env=env,
                                  capture_output=True, text=True, timeout=30)

    def test_quiet_and_heavy_pass_exit_codes_through(self):
        res = self.run_tool("quiet", "--", "bash", "-c", "echo $HOSTLEASE_QUIET; exit 4")
        self.assertEqual(res.returncode, 4)
        self.assertEqual(res.stdout.strip(), "1")
        self.assertIn("froze 0 unit", res.stderr)
        res = self.run_tool("heavy", "--name", "x", "--", "bash", "-c", "exit 6")
        self.assertEqual(res.returncode, 6)

    def test_status_is_json(self):
        res = self.run_tool("status")
        self.assertEqual(res.returncode, 0)
        self.assertIn("heavy", json.loads(res.stdout))


if __name__ == "__main__":
    unittest.main()
