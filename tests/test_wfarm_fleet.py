"""wfarm's fleet policy, live headroom, heat back-off, rank order, tail copies and `wfarm place`."""
from __future__ import annotations

from importlib.machinery import SourceFileLoader
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
WFARM = str(ROOT / "tools" / "wfarm")
_loader = SourceFileLoader("wfarm_tool", WFARM)
_spec = importlib.util.spec_from_loader("wfarm_tool", _loader)
wfarm = importlib.util.module_from_spec(_spec)
_loader.exec_module(wfarm)

FAKE_SSH = ("#!/bin/bash\n"
            "while [ $# -gt 0 ]; do case \"$1\" in -o|-J|-p|-i) shift 2;; -*) shift;; *) break;; esac; done\n"
            "[ -e \"$FAKE_DOWN/$1\" ] && { echo 'ssh: connect: no route' >&2; exit 255; }\n"
            "echo \"$1\" >> \"$FAKE_SSH_LOG\"; shift\n"
            "exec bash -c \"$*\"\n")


class RuleTest(unittest.TestCase):
    def test_parse_load(self):
        ld = wfarm.parse_load("x\nLOAD 8 0.5 70000 100000\n")
        self.assertEqual((ld["threads"], ld["busy"], ld["temp_c"], ld["crit_c"]), (8, 4.0, 70.0, 100.0))
        mac = wfarm.parse_load("LOAD 8 0.25 - -")
        self.assertEqual((mac["busy"], mac["temp_c"], mac["crit_c"]), (2.0, None, None))
        self.assertIsNone(wfarm.parse_load("nothing"))

    def test_room_counts_everything_running_and_heat(self):
        load = dict(threads=8, busy=6.0, temp_c=60.0, crit_c=100.0)
        self.assertEqual(wfarm.cpu_room(load, 5, 0), (1, False))        # int(7.2 - 6)
        self.assertEqual(wfarm.cpu_room(dict(load, busy=0.0), 5, 2), (3, False))  # workers cap first
        self.assertEqual(wfarm.cpu_room(None, 5, 2), (3, False))        # no reading: slots only
        hot = dict(load, busy=0.0, temp_c=91.0)                          # limit 90% of 100
        self.assertEqual(wfarm.cpu_room(hot, 5, 0), (0, True))
        self.assertEqual(wfarm.cpu_room(dict(hot, temp_c=88.0), 5, 0, hot=True), (0, True))   # 3 C hysteresis
        self.assertEqual(wfarm.cpu_room(dict(hot, temp_c=86.0), 5, 0, hot=True), (5, False))
        self.assertEqual(wfarm.cpu_room(dict(hot, temp_c=86.0), 5, 0, temp_limit=85.5), (0, True))

    def test_policy_fills_what_the_spec_leaves_out(self):
        policy = {"work": {"workers": 14, "wrap": ["systemd-run", "--"], "tags": ["igpu"], "rank": 2,
                           "temp_limit_c": 85.5, "hostname": "julgmkwork"},
                  "here": {"workers": 3, "hostname": wfarm.this_hostname()}}
        w = wfarm.with_policy("work", {"dir": "~/x"}, policy)
        self.assertEqual((w["ssh"], w["slots"], w["wrap"], w["rank"], w["temp_limit_c"]),
                         (["work"], 14, ["systemd-run", "--"], 2, 85.5))
        self.assertEqual(wfarm.with_policy("work", {"slots": 2, "wrap": []}, policy)["slots"], 2)
        self.assertEqual(wfarm.with_policy("work", {"slots": 2, "wrap": []}, policy)["wrap"], [])
        self.assertTrue(wfarm.with_policy("here", {}, policy)["local"])
        self.assertEqual(wfarm.with_policy("other", {"slots": 1}, policy), {"slots": 1})
        self.assertEqual(wfarm.with_policy("w2", {"fleet": "work"}, policy)["ssh"], ["work"])

    def test_shipped_policy_is_valid(self):
        hosts = json.loads((ROOT / "policy" / "fleet-hosts.json").read_text())["hosts"]
        ranks = [h["rank"] for h in hosts.values()]
        self.assertEqual(len(ranks), len(set(ranks)))
        for name, h in hosts.items():
            self.assertTrue(0 < h["workers"] <= int(0.9 * h["threads"]) + 1, name)
            self.assertTrue(h.get("hostname"), name)


class FleetRunTest(unittest.TestCase):
    def setup(self, tmp, policy=None):
        bin_dir, down, loads = Path(tmp, "bin"), Path(tmp, "down"), Path(tmp, "loads")
        for d in (bin_dir, down, loads):
            d.mkdir()
        (bin_dir / "ssh").write_text(FAKE_SSH)
        (bin_dir / "ssh").chmod(0o755)
        pol = Path(tmp, "policy.json")
        pol.write_text(json.dumps({"hosts": policy or {}}))
        env = dict(os.environ, HOME=tmp, FAKE_SSH_LOG=str(Path(tmp, "ssh.log")), FAKE_DOWN=str(down),
                   WFARM_BUSY_PROBE="flags", WFARM_FAKE_LOAD_DIR=str(loads), WFARM_FLEET=str(pol), WFARM_HUB="off",
                   PATH=f"{bin_dir}:{os.environ['PATH']}")
        env.pop("WFARM_LIVE", None)
        return loads, down, env

    def run_spec(self, tmp, spec, env):
        Path(tmp, "spec.json").write_text(json.dumps(spec))
        res = subprocess.run([sys.executable, WFARM, "run", "spec.json"], cwd=tmp, env=env,
                             capture_output=True, text=True, timeout=240)
        log = Path(tmp, ".wfarm", spec["name"], "coordinator.log").read_text()
        return res, log

    def test_hot_host_gets_nothing_until_it_cools(self):
        with tempfile.TemporaryDirectory() as tmp:
            loads, _, env = self.setup(tmp)
            (loads / "r1").write_text("8 0 95000 100000\n")     # over 90% of critical
            (loads / "r2").write_text("8 0 50000 100000\n")
            r1, r2 = Path(tmp, "r1"), Path(tmp, "r2")
            spec = {"name": "h", "poll_s": 5, "retries": 0,
                    "hosts": {"r1": {"ssh": ["hostA"], "slots": 2, "dir": str(r1)},
                              "r2": {"ssh": ["hostB"], "slots": 1, "dir": str(r2)}},
                    "jobs": [f"echo 8 0 50000 100000 > {loads}/r1; sleep 6; echo $WFARM_HOST > first.txt",
                             "echo $WFARM_HOST > second.txt", "echo $WFARM_HOST > third.txt"]}
            res, log = self.run_spec(tmp, spec, env)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr + log)
            self.assertIn("r1: CPU at its temperature limit (95 C)", log)
            self.assertIn("r1: cooled (50 C)", log)
            self.assertEqual((r2 / "first.txt").read_text().strip(), "r2")
            self.assertTrue(any((r1 / n).exists() for n in ("second.txt", "third.txt")), log)

    def test_busy_cpu_limits_slots_and_rank_orders_hosts(self):
        with tempfile.TemporaryDirectory() as tmp:
            policy = {"r1": {"rank": 2, "workers": 1, "hostname": "nohost-r1"},
                      "r2": {"rank": 1, "workers": 4, "hostname": "nohost-r2"}}
            loads, _, env = self.setup(tmp, policy)
            (loads / "r1").write_text("4 0 - -\n")
            (loads / "r2").write_text("4 0.75 - -\n")   # 3 of 4 busy: int(3.6 - 3) = 0 room
            r1, r2 = Path(tmp, "r1"), Path(tmp, "r2")
            spec = {"name": "r", "poll_s": 5, "retries": 0,
                    "hosts": {"r1": {"ssh": ["hostA"], "dir": str(r1)},
                              "r2": {"ssh": ["hostB"], "dir": str(r2)}},
                    "jobs": [f"echo 4 0 - - > {loads}/r2; echo $WFARM_HOST > a.txt",
                             "sleep 1; echo $WFARM_HOST > b.txt"]}
            res, log = self.run_spec(tmp, spec, env)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr + log)
            # r2 ranks first but had no room, so job 1 ran on r1; once r2 freed up it ranks first.
            self.assertTrue((r1 / "a.txt").exists())
            self.assertTrue((r2 / "b.txt").exists(), log)
            out = json.loads(res.stdout)
            self.assertIn("threads busy", out["hosts"]["r1"]["load"])

    def test_tail_copy_on_a_faster_free_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            loads, _, env = self.setup(tmp)
            for h in ("r1", "r2"):
                (loads / h).write_text("8 0 - -\n")
            r1, r2 = Path(tmp, "r1"), Path(tmp, "r2")
            cmd = 'if [ $WFARM_HOST = r2 ]; then sleep 60; fi; echo $WFARM_HOST > out-$WFARM_JOB.txt'
            spec = {"name": "t", "poll_s": 5, "retries": 0,
                    "hosts": {"r1": {"ssh": ["hostA"], "slots": 1, "dir": str(r1)},
                              "r2": {"ssh": ["hostB"], "slots": 1, "dir": str(r2)}},
                    "jobs": [cmd] * 4}
            res, log = self.run_spec(tmp, spec, env)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr + log)
            self.assertIn("tail copy on r1", log)
            self.assertEqual(json.loads(res.stdout)["counts"], {"done": 4})
            self.assertFalse(list(r2.glob("out-*.txt")), "the slow copy should have been stopped")
            self.assertEqual(len(list(r1.glob("out-*.txt"))), 4)

    def test_compute_hub_caps_hosts_and_gets_its_lease_back(self):
        calls = []

        class Hub(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                calls.append((self.path, body))
                ans = {"lease_id": "cpu-test", "more": {"r1": 1, "r2": 0}} if self.path.endswith("/hold") else {}
                data = json.dumps(ans).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                data = json.dumps({"place_fleet": {"r1": 2}, "place": {"r1": 2}, "unplaced": 0, "hosts": {}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Hub)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                policy = {"r1": {"rank": 1, "workers": 3, "hostname": "nohost-r1"},
                          "r2": {"rank": 2, "workers": 3, "hostname": "nohost-r2"}}
                loads, _, env = self.setup(tmp, policy)
                for h in ("r1", "r2"):
                    (loads / h).write_text("8 0 - -\n")
                env["WFARM_HUB"] = f"http://127.0.0.1:{srv.server_port}"
                r1, r2 = Path(tmp, "r1"), Path(tmp, "r2")
                spec = {"name": "hub", "poll_s": 5, "retries": 0, "tail_copies": False,
                        "hosts": {"r1": {"ssh": ["hostA"], "dir": str(r1)}, "r2": {"ssh": ["hostB"], "dir": str(r2)}},
                        "jobs": ["echo $WFARM_HOST > out-$WFARM_JOB.txt"] * 3}
                res, log = self.run_spec(tmp, spec, env)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr + log)
                self.assertIn("compute hub: holding workers in its ledger", log)
                self.assertEqual(len(list(r1.glob("out-*.txt"))), 3)   # the hub allowed r1 only
                self.assertFalse(list(r2.glob("out-*.txt")))
                holds = [b for p, b in calls if p.endswith("/hold")]
                self.assertEqual(holds[0]["requester"], "wfarm:hub")
                self.assertTrue(any(b.get("lease_id") == "cpu-test" for b in holds[1:]))
                self.assertIn(("/api/fleet/cpu/release/cpu-test", {}), calls)
                place = json.loads(subprocess.run([sys.executable, WFARM, "place", "2"], env=env, capture_output=True,
                                                  text=True, timeout=60).stdout)
                self.assertEqual((place["source"], place["place"]), ("hub", {"r1": 2}))
        finally:
            srv.shutdown()
            srv.server_close()

    def test_place_fills_rank_order_and_reports_sleeping_hosts(self):
        with tempfile.TemporaryDirectory() as tmp:
            policy = {"hostA": {"rank": 2, "workers": 5, "threads": 8, "hostname": "x-a", "tags": ["gpu"]},
                      "hostB": {"rank": 1, "workers": 2, "threads": 4, "hostname": "x-b"},
                      "hostC": {"rank": 3, "workers": 8, "threads": 20, "hostname": "x-c", "tags": ["gpu"],
                                "wake": ["true"], "wake_for": ["gpu"]}}
            loads, down, env = self.setup(tmp, policy)
            (loads / "hostA").write_text("8 0.5 - -\n")   # int(7.2 - 4) = 3
            (loads / "hostB").write_text("4 0 - -\n")
            (down / "hostC").touch()
            res = subprocess.run([sys.executable, WFARM, "place", "6"], env=env, capture_output=True,
                                 text=True, timeout=60)
            out = json.loads(res.stdout)
            self.assertEqual(out["place"], {"hostB": 2, "hostA": 3})
            self.assertEqual(out["unplaced"], 1)
            self.assertEqual(out["hosts"]["hostC"]["status"], "asleep")
            self.assertNotIn("wake", out)                  # hostC wakes for GPU work only
            gpu = json.loads(subprocess.run([sys.executable, WFARM, "place", "6", "--needs", "gpu"], env=env,
                                            capture_output=True, text=True, timeout=60).stdout)
            self.assertEqual(gpu["place"], {"hostA": 3})
            self.assertEqual(gpu["wake"], {"hostC": ["true"]})


if __name__ == "__main__":
    unittest.main()
