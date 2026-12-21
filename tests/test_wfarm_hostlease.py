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
            env = dict(os.environ, HOME=tmp, WFARM_BUSY_PROBE="flags", WFARM_LIVE="0", WFARM_HUB="off", WFARM_FLEET=str(Path(tmp, "no-policy.json")))  # no clim offline verdict under this HOME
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

    def test_ssh_and_via_hosts_with_fake_ssh(self):
        """A fake ssh runs the remote command locally, so sync, launch, poll, via and pull all run for real."""
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir, local, r1, r2 = (Path(tmp, n) for n in ("bin", "local", "r1", "r2"))
            for d in (bin_dir, local):
                d.mkdir()
            log = Path(tmp, "ssh.log")
            fake = bin_dir / "ssh"
            fake.write_text("#!/bin/bash\n"
                            "while [ $# -gt 0 ]; do case \"$1\" in -o|-J|-p|-i) shift 2;; -*) shift;; *) break;; esac; done\n"
                            "echo \"$1\" >> \"$FAKE_SSH_LOG\"; shift\n"
                            "exec bash -c \"$*\"\n")
            fake.chmod(0o755)
            (local / "lib").mkdir()
            (local / "lib" / "tool.sh").write_text("echo tool-v2\n")
            (local / "node_modules").mkdir()
            (local / "node_modules" / "big").write_text("x")
            spec = {
                "name": "v", "poll_s": 5, "retries": 0,
                "hosts": {"r1": {"ssh": ["hostA"], "slots": 1, "dir": str(r1), "env": {"PAR": "3"}},
                          "r2": {"ssh": ["hostB"], "via": ["jump"], "slots": 1, "dir": str(r2)}},
                "sync": ["lib"], "sync_exclude": ["node_modules/"],
                "jobs": [f"mkdir -p out && bash lib/tool.sh > out/{i}.txt && echo $WFARM_HOST $PAR >> out/{i}.txt"
                         for i in range(4)],
                "pull": ["out/**"], "local_dir": str(local),
            }
            Path(tmp, "spec.json").write_text(json.dumps(spec))
            env = dict(os.environ, HOME=tmp, WFARM_BUSY_PROBE="flags", WFARM_LIVE="0", WFARM_HUB="off", WFARM_FLEET=str(Path(tmp, "no-policy.json")), FAKE_SSH_LOG=str(log),
                       PATH=f"{bin_dir}:{os.environ['PATH']}")
            res = subprocess.run([sys.executable, WFARM, "run", "spec.json"], cwd=tmp, env=env,
                                 capture_output=True, text=True, timeout=180)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertEqual(json.loads(res.stdout)["counts"], {"done": 4})
            self.assertFalse((r1 / "node_modules").exists())
            pulled = sorted(local.glob("out/*.txt"))
            self.assertEqual(len(pulled), 4)
            texts = [p.read_text().split() for p in pulled]
            self.assertTrue(all(t[0] == "tool-v2" for t in texts))
            self.assertIn(["tool-v2", "r1", "3"], texts)
            hops = log.read_text().split()
            self.assertIn("jump", hops)
            self.assertIn("hostB", hops)

    def test_bad_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "s.json").write_text(json.dumps({"name": "x", "hosts": {}, "jobs": []}))
            res = subprocess.run([sys.executable, WFARM, "run", "s.json"], cwd=tmp,
                                 capture_output=True, text=True, timeout=30)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("no jobs", res.stderr)


FAKE_SSH = ("#!/bin/bash\n"
            "while [ $# -gt 0 ]; do case \"$1\" in -o|-J|-p|-i) shift 2;; -*) shift;; *) break;; esac; done\n"
            "[ -e \"$FAKE_DOWN/$1\" ] && { echo 'ssh: connect: no route' >&2; exit 255; }\n"
            "echo \"$1\" >> \"$FAKE_SSH_LOG\"; shift\n"
            "exec bash -c \"$*\"\n")


class WfarmRegroupTest(unittest.TestCase):
    """Hosts that drop off, come back, get busy, or lack a capability (fake ssh, real processes)."""

    def setup(self, tmp):
        bin_dir, down = Path(tmp, "bin"), Path(tmp, "down")
        bin_dir.mkdir()
        down.mkdir()
        (bin_dir / "ssh").write_text(FAKE_SSH)
        (bin_dir / "ssh").chmod(0o755)
        env = dict(os.environ, HOME=tmp, FAKE_SSH_LOG=str(Path(tmp, "ssh.log")), FAKE_DOWN=str(down),
                   WFARM_BUSY_PROBE="flags", WFARM_LIVE="0", WFARM_HUB="off", WFARM_FLEET=str(Path(tmp, "no-policy.json")), PATH=f"{bin_dir}:{os.environ['PATH']}")
        return down, env

    def run_spec(self, tmp, spec, env):
        Path(tmp, "spec.json").write_text(json.dumps(spec))
        res = subprocess.run([sys.executable, WFARM, "run", "spec.json"], cwd=tmp, env=env,
                             capture_output=True, text=True, timeout=240)
        log = Path(tmp, ".wfarm", spec["name"], "coordinator.log").read_text()
        return res, log

    def test_unreachable_host_rejoins_and_loses_the_race(self):
        with tempfile.TemporaryDirectory() as tmp:
            down, env = self.setup(tmp)
            r1, r2 = Path(tmp, "r1"), Path(tmp, "r2")
            # Job 1 cuts r1 off as soon as it starts there and would run a minute; job 2 reconnects r1 later.
            spec = {
                "name": "g", "poll_s": 5, "retries": 0, "host_down_after": 1, "reprobe_s": 5, "orphan_s": 5,
                "hosts": {"r1": {"ssh": ["hostA"], "slots": 1, "dir": str(r1)},
                          "r2": {"ssh": ["hostB"], "slots": 2, "dir": str(r2)}},
                "jobs": [f'if [ $WFARM_HOST = r1 ]; then touch {down}/hostA; sleep 60; fi; echo $WFARM_HOST > one.txt',
                         f"sleep 25; rm -f {down}/hostA"],
            }
            res, log = self.run_spec(tmp, spec, env)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr + log)
            out = json.loads(res.stdout)
            self.assertEqual(out["counts"], {"done": 2})
            self.assertIn("r1: unreachable", log)
            self.assertIn("extra run on r2", log)
            self.assertIn("r1: ready again", log)
            self.assertEqual((r2 / "one.txt").read_text().strip(), "r2")
            self.assertFalse((r1 / "one.txt").exists())
            self.assertTrue((r1 / ".wfarm" / "g" / "1.cancelled").exists())

    def test_busy_host_tags_and_alternate_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            down, env = self.setup(tmp)
            busy = Path(tmp, "busy")
            busy.mkdir()
            (busy / "r1").touch()
            (down / "deadhost").touch()
            r1, r2 = Path(tmp, "r1"), Path(tmp, "r2")
            spec = {
                "name": "b", "poll_s": 5, "retries": 0,
                "busy_check": f'[ -e "{busy}/$WFARM_HOST" ]',
                "hosts": {"r1": {"ssh": ["hostA"], "slots": 2, "dir": str(r1), "tags": ["gpu"]},
                          "r2": {"ssh": ["deadhost"], "alt": [{"ssh": ["hostB"]}], "slots": 2, "dir": str(r2)}},
                "jobs": [{"cmd": "echo $WFARM_HOST > gpu1.txt", "needs": ["gpu"]},
                         {"cmd": "echo $WFARM_HOST > gpu2.txt", "needs": ["gpu"]},
                         f"sleep 12; rm -f {busy}/r1; echo $WFARM_HOST > plain.txt"],
            }
            res, log = self.run_spec(tmp, spec, env)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr + log)
            self.assertEqual(json.loads(res.stdout)["counts"], {"done": 3})
            self.assertIn("r1: busy (busy_check)", log)
            self.assertIn("r1: free again", log)
            self.assertTrue((r1 / "gpu1.txt").exists() and (r1 / "gpu2.txt").exists())
            self.assertEqual((r2 / "plain.txt").read_text().strip(), "r2")
            self.assertNotIn("deadhost", Path(tmp, "ssh.log").read_text())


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
