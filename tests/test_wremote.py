from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load_wremote():
    loader = importlib.machinery.SourceFileLoader("wremote_under_test", str(ROOT / "tools" / "wremote"))
    spec = importlib.util.spec_from_loader("wremote_under_test", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


STATE = {
    "hub": {"ip": "100.0.0.1", "user": "user", "pubkey": "ssh-ed25519 AAAAhub", "host_key": "ssh-ed25519 AAAAhkv"},
    "leaf1": {"ip": "100.0.0.2", "user": "user", "pubkey": "ssh-ed25519 AAAAleaf1", "host_key": "ssh-ed25519 AAAAhks"},
    "leaf2": {"ip": "100.0.0.3", "user": "user", "pubkey": "ssh-ed25519 AAAAleaf2", "host_key": "ssh-ed25519 AAAAhkw"},
}


class MeshRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = load_wremote()

    def test_conf_lists_every_other_member_with_pinned_known_hosts(self):
        conf = self.w.render_conf("leaf2", STATE)
        self.assertIn("Host hub\n    HostName 100.0.0.1", conf)
        self.assertIn("Host leaf1\n", conf)
        self.assertNotIn("Host leaf2", conf)
        self.assertIn("UserKnownHostsFile ~/.ssh/known_hosts ~/.ssh/weft-mesh_known_hosts", conf)
        known = self.w.render_known_hosts("leaf2", STATE)
        self.assertEqual(known.splitlines(), ["hub,100.0.0.1 ssh-ed25519 AAAAhkv",
                                              "leaf1,100.0.0.2 ssh-ed25519 AAAAhks"])

    def test_member_without_ip_is_left_out(self):
        state = {**STATE, "laptop": {"user": "user"}}
        self.assertNotIn("laptop", self.w.render_conf("leaf2", state))


class MeshApplyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = load_wremote()

    def apply(self, home: Path, payload: dict) -> dict:
        r = subprocess.run([sys.executable, "-c", self.w.APPLY, json.dumps(payload)],
                           capture_output=True, text=True, env={**os.environ, "HOME": str(home)})
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_apply_is_idempotent_and_respects_hand_placed_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".ssh").mkdir()
            (home / ".ssh" / "config").write_text("Host hub\n    HostName old.example\n")
            # A deliberately restricted line for leaf1's key must survive untouched.
            hand = 'command="gate" ssh-ed25519 AAAAleaf1 leaf1-gated'
            (home / ".ssh" / "authorized_keys").write_text(hand + "\n")
            payload = self.w.payload_for("leaf2", STATE)

            first = self.apply(home, payload)
            ak = (home / ".ssh" / "authorized_keys").read_text()
            self.assertTrue(ak.startswith(hand + "\n"))
            self.assertIn("ssh-ed25519 AAAAhub weft-mesh:hub", ak)
            self.assertNotIn("weft-mesh:leaf1", ak)
            self.assertTrue(any("leaf1:" in n for n in first["notes"]))
            cfg = (home / ".ssh" / "config").read_text()
            self.assertEqual(cfg.count(self.w.INCLUDE), 1)
            self.assertLess(cfg.index(self.w.INCLUDE), cfg.index("Host hub"))
            self.assertEqual(oct((home / ".ssh" / "authorized_keys").stat().st_mode & 0o777), "0o600")
            mesh = json.loads((home / ".config" / "agents" / "mesh.json").read_text())
            self.assertEqual(mesh["self"], "leaf2")

            second = self.apply(home, payload)
            self.assertEqual(second["changed"], [])

    def test_block_is_replaced_when_a_member_leaves(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.apply(home, self.w.payload_for("leaf2", STATE))
            smaller = {k: v for k, v in STATE.items() if k != "hub"}
            self.apply(home, self.w.payload_for("leaf2", smaller))
            ak = (home / ".ssh" / "authorized_keys").read_text()
            self.assertNotIn("AAAAhub", ak)
            self.assertEqual(ak.count(self.w.BEGIN), 1)


class RunQuotingTests(unittest.TestCase):
    def test_local_run_keeps_one_argument_as_a_shell_string(self):
        w = load_wremote()
        r = w.execute("local", w.PATH_PREFIX + "echo a | tr a b")
        self.assertEqual(r.stdout.strip(), "b")


class WakeTests(unittest.TestCase):
    def setUp(self):
        self.w = load_wremote()

    def test_wake_entry_distinguishes_sites_sharing_same_subnet(self):
        from unittest.mock import patch
        state = {
            "hub": {"ip": "100.0.0.1", "lan": {"mac": "aa:aa:aa:aa:aa:01", "lan_ip": "192.168.1.100", "broadcast": "192.168.1.255", "gw_mac": "28:94:01:57:ce:cb", "capable": False}},
            "gpu": {"ip": "100.0.0.2", "lan": {"mac": "aa:aa:aa:aa:aa:02", "lan_ip": "192.168.1.113", "broadcast": "192.168.1.255", "gw_mac": "28:94:01:57:ce:cb", "capable": True}},
            "other_site": {"ip": "100.0.0.3", "lan": {"mac": "aa:aa:aa:aa:aa:03", "lan_ip": "192.168.1.125", "broadcast": "192.168.1.255", "gw_mac": "11:22:33:44:55:66", "capable": True}},
        }
        with patch.object(self.w, "owner_name", return_value="hub"), patch.object(self.w, "read_json", return_value={}):
            gpu_wake = self.w.wake_entry_for("gpu", state)
            other_wake = self.w.wake_entry_for("other_site", state)
        self.assertEqual(gpu_wake["relay"], "hub")
        self.assertEqual(gpu_wake["gw_mac"], "28:94:01:57:ce:cb")
        # other_site shares 192.168.1.255 with hub, but has a different router MAC -> must not pick hub as relay.
        self.assertNotIn("relay", other_wake)

    def test_send_wol_relays_when_remote_site_shares_same_broadcast(self):
        from unittest.mock import patch
        wake = {"mac": "c4:03:a8:bb:9b:ee", "lan_ip": "192.168.1.113", "broadcast": "192.168.1.255",
                "gw_mac": "28:94:01:57:ce:cb", "relay": "venge"}
        known = {"venge": "venge", "alienware": "alienware", "work": "local"}
        calls = []
        fake_ok = subprocess.CompletedProcess(["ssh"], 0, "", "")
        with patch.object(self.w, "_local_broadcasts", return_value={"192.168.1.255"}), \
             patch.object(self.w, "_local_gw_macs", return_value={"11:22:33:44:55:66"}), \
             patch.object(self.w, "_send_wol_local", side_effect=AssertionError("must not send locally on another site")), \
             patch.object(self.w, "execute", side_effect=lambda h, s, timeout=20: (calls.append((h, s)), fake_ok)[1]):
            via = self.w._send_wol("alienware", wake, known)
        self.assertEqual(via, "via venge")
        self.assertEqual(calls[0], ("venge", "~/.local/bin/wremote wake-lan alienware"))

    def test_send_wol_uses_local_lan_when_gw_mac_matches(self):
        from unittest.mock import patch
        wake = {"mac": "c4:03:a8:bb:9b:ee", "lan_ip": "192.168.1.113", "broadcast": "192.168.1.255",
                "gw_mac": "28:94:01:57:ce:cb", "relay": "venge"}
        known = {"venge": "venge", "peer_same_lan": "local"}
        sent = []
        with patch.object(self.w, "_local_gw_macs", return_value={"28:94:01:57:ce:cb"}), \
             patch.object(self.w, "_send_wol_local", side_effect=lambda *a: sent.append(a)):
            via = self.w._send_wol("alienware", wake, known)
        self.assertEqual(via, "local LAN")
        self.assertEqual(len(sent), 1)

    def test_wake_lan_rejects_bad_names_and_off_lan_targets(self):
        from unittest.mock import patch
        self.assertEqual(self.w.cmd_wake_lan("alienware;rm"), 2)
        wake = {"mac": "c4:03:a8:bb:9b:ee", "lan_ip": "192.168.1.113", "broadcast": "192.168.1.255",
                "gw_mac": "28:94:01:57:ce:cb", "relay": "venge"}
        with patch.object(self.w, "_wake_info", return_value=wake), \
             patch.object(self.w, "members", return_value={"venge": "venge", "work": "local"}), \
             patch.object(self.w, "_local_gw_macs", return_value={"11:22:33:44:55:66"}):
            self.assertEqual(self.w.cmd_wake_lan("alienware"), 1)
        sent = []
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(self.w, "WAKE_STATE_DIR", Path(tmp)), \
             patch.object(self.w, "_wake_info", return_value=wake), \
             patch.object(self.w, "members", return_value={"venge": "local"}), \
             patch.object(self.w, "_send_wol_local", side_effect=lambda *a: sent.append(a)):
            self.assertEqual(self.w.cmd_wake_lan("alienware"), 0)
            # Immediate repeat within cooldown must fail closed (rate limited).
            self.assertEqual(self.w.cmd_wake_lan("alienware"), 1)
        self.assertEqual(sent, [("c4:03:a8:bb:9b:ee", "192.168.1.255", "192.168.1.113")])

    def test_send_wol_local_rejects_public_ips_and_bad_macs(self):
        with self.assertRaises(ValueError):
            self.w._send_wol_local("ff:ff:ff:ff:ff:ff", "192.168.1.255", "192.168.1.113")
        with self.assertRaises(ValueError):
            self.w._send_wol_local("00:00:00:00:00:00", "192.168.1.255", "192.168.1.113")
        with self.assertRaises(RuntimeError):
            self.w._send_wol_local("c4:03:a8:bb:9b:ee", "8.8.8.8", "1.1.1.1")

    def test_macos_gateway_mac_is_normalised_and_skips_vpn(self):
        from unittest.mock import patch
        outs = {"netstat": "Destination Gateway Flags Netif Expire\ndefault 192.168.1.1 UGScg en0\n"
                           "default 100.64.0.1 UGSI utun4\n",
                "arp": "? (192.168.1.1) at 28:94:1:57:ce:cb on en0 ifscope [ethernet]\n"}
        with patch.object(self.w.sys, "platform", "darwin"), \
             patch.object(self.w.subprocess, "check_output", side_effect=lambda cmd, **kw: outs[cmd[0]]):
            self.assertEqual(self.w._local_gw_macs(), {"28:94:01:57:ce:cb"})

    def test_ssh_awake_handles_timeout_without_crashing(self):
        from unittest.mock import patch
        with patch.object(self.w.subprocess, "run", side_effect=subprocess.TimeoutExpired(["ssh"], 8)):
            self.assertFalse(self.w._ssh_awake("alienware"))

    def test_wake_one_polls_until_awake_and_extends_lease(self):
        from unittest.mock import patch
        wake = {"mac": "c4:03:a8:bb:9b:ee", "lan_ip": "192.168.1.113", "broadcast": "192.168.1.255", "relay": "venge"}
        awake_seq = iter([False, False, True])
        leases = []
        with patch.object(self.w, "_ssh_awake", side_effect=lambda h: next(awake_seq)), \
             patch.object(self.w, "_wake_info", return_value=wake), \
             patch.object(self.w, "_send_wol", return_value="via venge"), \
             patch.object(self.w, "_extend_wake_lease", side_effect=lambda h, l, f: (leases.append((h, l, f)), "held 300s")[1]), \
             patch.object(self.w.time, "sleep"):
            ok, msg = self.w.wake_one("alienware", "alienware", {"venge": "venge"}, wait=True, timeout=60, lease=300, full_speed=True)
        self.assertTrue(ok)
        self.assertIn("via venge", msg)
        self.assertIn("held 300s", msg)
        self.assertEqual(leases, [("alienware", 300, True)])


if __name__ == "__main__":
    unittest.main()
