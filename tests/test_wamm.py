#!/usr/bin/env python3
"""Unit and integration tests for wamm, wamm-mcp, and scripts/amm-mcp."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
import wave

REPO = Path(__file__).resolve().parent.parent
WAMM_PATH = REPO / "tools" / "wamm"
WAMM_MCP_PATH = REPO / "tools" / "wamm-mcp"
AMM_MCP_SCRIPT = REPO / "scripts" / "amm-mcp"


def _load_wamm():
    loader = importlib.machinery.SourceFileLoader("wamm_mod", str(WAMM_PATH))
    spec = importlib.util.spec_from_loader("wamm_mod", loader)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class _MockAmmHandler(BaseHTTPRequestHandler):
    routes: dict[str, tuple[int, dict]] = {}

    def log_message(self, format, *args):
        return

    def _send_json(self, code: int, payload):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in self.routes:
            code, payload = self.routes[path]
            self._send_json(code, payload)
            return
        self._send_json(404, {"detail": f"not found: {path}"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        _ = self.rfile.read(length) if length else b""
        path = self.path.split("?", 1)[0]
        if path in self.routes:
            code, payload = self.routes[path]
            self._send_json(code, payload)
            return
        self._send_json(404, {"detail": f"not found: {path}"})


def _start_mock_server(routes: dict[str, tuple[int, dict]]) -> tuple[HTTPServer, int]:
    handler = type("BoundHandler", (_MockAmmHandler,), {"routes": routes})
    srv = HTTPServer(("127.0.0.1", 0), handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, port


class WammTests(unittest.TestCase):
    def test_launchd_plist_security_invariants(self):
        wamm = _load_wamm()
        doc = wamm.render_launchd_plist(
            host="venge",
            hostname="100.111.37.25",
            user="julian",
            ssh_port=22,
            local_port=8765,
            remote_port=8765,
            key_path=Path("/Users/julian/.ssh/amm-peer-venge"),
            home=Path("/Users/julian"),
        )
        self.assertEqual(doc["Label"], "me.unattached.amm-peer.venge")
        self.assertTrue(doc["KeepAlive"])
        self.assertTrue(doc["RunAtLoad"])
        args = doc["ProgramArguments"]
        self.assertIn("-F", args)
        self.assertIn("/dev/null", args)
        self.assertIn("IdentitiesOnly=yes", args)
        self.assertIn("StrictHostKeyChecking=yes", args)
        self.assertIn("127.0.0.1:8765:127.0.0.1:8765", args)
        self.assertTrue(any("weft-mesh_known_hosts" in a for a in args))

    def test_pcm_to_wav_roundtrip(self):
        wamm = _load_wamm()
        pcm = b"\x00\x00\x10\x00" * 100
        wav = wamm.pcm_to_wav_bytes(pcm, sample_rate=24000)
        with wave.open(io.BytesIO(wav), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getframerate(), 24000)
            self.assertEqual(wf.readframes(wf.getnframes()), pcm)

    def test_fleet_snapshot_and_mcp_protocol(self):
        hub_openapi = {
            "paths": {
                "/api/status": {"get": {"operationId": "get_status"}},
                "/api/studio/private/feed": {"get": {"operationId": "private_feed"}},
                "/api/llm/load": {"post": {"operationId": "load_llm"}},
            }
        }
        hub_srv, hub_port = _start_mock_server({
            "/api/status": (200, {
                "git_sha": "abc1234",
                "gpu": {"name": "RTX 4090", "used_mb": 4096, "total_mb": 24564, "util": 12, "temperature_c": 42},
                "engines": {"llm": {"loaded": [{"key": "qwen/qwen3.8-27b", "status": "idle"}]}},
                "game_mode": {"active": False},
            }),
            "/api/gpu/occupancy": (200, {
                "free_mb": 20468, "governor": {"claims": [], "brake": None},
                "tenants": [{"name": "llm", "held_mb": 4000, "movable": True, "busy": False, "recent": False}],
                "gpu_leases": [],
            }),
            "/agent/v1/models": (200, {"data": [{"id": "qwen/qwen3.8-27b", "context_length": 65536}]}),
            "/api/fleet/status": (200, {"nodes": []}),
            "/openapi.json": (200, hub_openapi),
        })
        sd_srv, sd_port = _start_mock_server({
            "/api/status": (200, {
                "git_sha": "abc1234",
                "gpu": {"name": "RTX 3090", "used_mb": 2048, "total_mb": 24576, "util": 4, "temperature_c": 35},
                "engines": {"llm": {"loaded": []}},
            }),
            "/api/gpu/occupancy": (200, {
                "free_mb": 22528, "governor": {"claims": [], "brake": None}, "tenants": [], "gpu_leases": [],
            }),
            "/agent/v1/models": (200, {"data": [{"id": "qwen/qwen3.8-27b", "context_length": 65536}]}),
        })
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                peers_dir = tmp_path / "peers"
                peers_dir.mkdir()
                (peers_dir / "venge.env").write_text(
                    f"AMM_PEER_HOSTNAME=100.111.37.25\nAMM_PEER_USER=julian\nAMM_PEER_SSH_PORT=22\n"
                    f"AMM_PEER_LOCAL_PORT={hub_port}\nAMM_PEER_REMOTE_PORT=8765\nAMM_PEER_ROLE=hub\n",
                    encoding="utf-8",
                )
                (peers_dir / "sd.env").write_text(
                    f"AMM_PEER_HOSTNAME=100.104.53.92\nAMM_PEER_USER=julian\nAMM_PEER_SSH_PORT=22\n"
                    f"AMM_PEER_LOCAL_PORT={sd_port}\nAMM_PEER_REMOTE_PORT=8765\nAMM_PEER_ROLE=peer\n",
                    encoding="utf-8",
                )
                (peers_dir / "alienware.env").write_text(
                    "AMM_PEER_HOSTNAME=100.106.49.30\nAMM_PEER_USER=julian\nAMM_PEER_SSH_PORT=22\n"
                    "AMM_PEER_LOCAL_PORT=19999\nAMM_PEER_REMOTE_PORT=8765\nAMM_PEER_ROLE=peer\nAMM_PEER_WAKEABLE=1\n",
                    encoding="utf-8",
                )
                client_cfg = tmp_path / "client.json"
                client_cfg.write_text(json.dumps({"hub": "venge", "mode": "client"}), encoding="utf-8")
                mesh_json = tmp_path / "mesh.json"
                mesh_json.write_text(json.dumps({
                    "members": {"alienware": {"ip": "100.106.49.30", "wake": {"relay": "venge"}}}
                }), encoding="utf-8")

                env = dict(
                    os.environ,
                    AMM_PEERS_DIR=str(peers_dir),
                    AMM_CLIENT_CONFIG=str(client_cfg),
                    WEFT_MESH_JSON=str(mesh_json),
                    AMM_MCP_USAGE_LOG=str(tmp_path / "mcp-usage.jsonl"),
                )

                # Test CLI `wamm status --json`
                r = subprocess.run([str(WAMM_PATH), "status", "--json"], env=env, capture_output=True, text=True, check=True)
                snap = json.loads(r.stdout)
                self.assertEqual(snap["hub"], "venge")
                by_name = {n["name"]: n for n in snap["nodes"]}
                self.assertTrue(by_name["venge"]["online"])
                self.assertTrue(by_name["sd"]["online"])
                self.assertEqual(by_name["alienware"]["state"], "sleeping-wakeable")
                self.assertEqual(by_name["alienware"]["wake_relay"], "venge")

                # Test `wamm-mcp` stdio JSON-RPC (initialize, tools/list, fleet_status, privacy refusal)
                reqs = [
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                    {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "amm_fleet_status", "arguments": {}}},
                    {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
                        "name": "amm_api_read", "arguments": {"operation": "private_feed", "target": "venge"}
                    }},
                    {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {
                        "name": "amm_api_action", "arguments": {"operation": "load_llm", "body": {"on_contention": "evict"}, "target": "venge"}
                    }},
                ]
                stdin_data = "".join(json.dumps(x) + "\n" for x in reqs)
                mp = subprocess.run([str(WAMM_MCP_PATH)], input=stdin_data, env=env, capture_output=True, text=True, check=True)
                replies = [json.loads(line) for line in mp.stdout.strip().splitlines()]
                self.assertEqual(len(replies), 5)
                self.assertEqual(replies[0]["result"]["serverInfo"]["name"], "wamm")
                tool_map = {t["name"]: t for t in replies[1]["result"]["tools"]}
                self.assertTrue(tool_map["amm_fleet_status"]["annotations"]["readOnlyHint"])
                self.assertIn("amm_wake_peer", tool_map)
                fleet_reply = json.loads(replies[2]["result"]["content"][0]["text"])
                self.assertEqual(fleet_reply["hub"], "venge")
                self.assertTrue(replies[3]["result"]["isError"])
                self.assertIn("Private Studio", replies[3]["result"]["content"][0]["text"])
                self.assertTrue(replies[4]["result"]["isError"])
                self.assertIn("auto-approve eviction", replies[4]["result"]["content"][0]["text"])
        finally:
            hub_srv.shutdown()
            hub_srv.server_close()
            sd_srv.shutdown()
            sd_srv.server_close()

    def test_amm_mcp_adapter_dormant_and_apply_and_preserve_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            env = dict(os.environ, HOME=str(fake_home), XDG_CONFIG_HOME=str(fake_home / ".config"))

            # 1. Dormant when client.json absent
            r = subprocess.run([str(AMM_MCP_SCRIPT), "--check", "claude"], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0)
            self.assertFalse((fake_home / ".claude.json").exists())

            # 2. Enable client mode via client.json -> check fails (needs apply), apply succeeds, check passes
            (fake_home / ".config/amm").mkdir(parents=True)
            (fake_home / ".config/amm/client.json").write_text('{"hub":"venge","mode":"client"}\n', encoding="utf-8")

            for cli in ("claude", "codex", "gemini"):
                r_chk = subprocess.run([str(AMM_MCP_SCRIPT), "--check", cli], env=env, capture_output=True, text=True)
                self.assertEqual(r_chk.returncode, 1, f"{cli} should need wiring")
                r_app = subprocess.run([str(AMM_MCP_SCRIPT), cli], env=env, capture_output=True, text=True)
                self.assertEqual(r_app.returncode, 0, f"{cli} apply failed: {r_app.stderr}")
                r_chk2 = subprocess.run([str(AMM_MCP_SCRIPT), "--check", cli], env=env, capture_output=True, text=True)
                self.assertEqual(r_chk2.returncode, 0, f"{cli} should pass after apply")

            # 3. Existing local AMM daemon entry is preserved without error or overwrite
            claude_path = fake_home / ".claude.json"
            local_entry = {
                "mcpServers": {
                    "amm": {
                        "type": "stdio",
                        "command": "/home/julian/AI/amm/.venv/bin/python",
                        "args": ["/home/julian/AI/amm/daemon/mcp_server.py"],
                    }
                }
            }
            claude_path.write_text(json.dumps(local_entry), encoding="utf-8")
            r_local = subprocess.run([str(AMM_MCP_SCRIPT), "--check", "claude"], env=env, capture_output=True, text=True)
            self.assertEqual(r_local.returncode, 0)
            self.assertEqual(json.loads(claude_path.read_text(encoding="utf-8")), local_entry)

    def test_wptc_end_to_end_batch_and_mutation_denial(self):
        wptc_path = REPO / "tools" / "wptc"
        hub_srv, hub_port = _start_mock_server({
            "/api/status": (200, {
                "git_sha": "abc1234",
                "gpu": {"name": "RTX 4090", "used_mb": 3000, "total_mb": 24564, "util": 5, "temperature_c": 40},
                "engines": {"llm": {"loaded": []}},
            }),
            "/api/gpu/occupancy": (200, {
                "free_mb": 21564, "governor": {"claims": [], "brake": None}, "tenants": [], "gpu_leases": [],
            }),
            "/agent/v1/models": (200, {"data": [{"id": "qwen/qwen3.8-27b", "context_length": 65536}]}),
            "/api/fleet/status": (200, {"nodes": []}),
            "/api/fleet/models/matrix": (200, {"nodes": [], "models": [{"model": "qwen/qwen3.8-27b", "nodes": {}}], "total_models": 1}),
            "/api/quick/presets": (200, [{"key": "z-image", "label": "Z-Image Turbo", "kind": "image"}]),
        })
        sd_srv, sd_port = _start_mock_server({
            "/api/status": (200, {
                "git_sha": "abc1234",
                "gpu": {"name": "RTX 3090", "used_mb": 2000, "total_mb": 24576, "util": 2, "temperature_c": 35},
                "engines": {"llm": {"loaded": []}},
            }),
            "/api/gpu/occupancy": (200, {
                "free_mb": 22576, "governor": {"claims": [], "brake": None}, "tenants": [], "gpu_leases": [],
            }),
            "/agent/v1/models": (200, {"data": []}),
        })
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                local_bin = tmp_path / ".local/bin"
                local_bin.mkdir(parents=True)
                os.symlink(WAMM_MCP_PATH, local_bin / "wamm-mcp")
                peers_dir = tmp_path / ".config/amm/peers"
                peers_dir.mkdir(parents=True)
                (peers_dir / "venge.env").write_text(
                    f"AMM_PEER_HOSTNAME=100.111.37.25\nAMM_PEER_USER=julian\nAMM_PEER_SSH_PORT=22\n"
                    f"AMM_PEER_LOCAL_PORT={hub_port}\nAMM_PEER_REMOTE_PORT=8765\nAMM_PEER_ROLE=hub\n",
                    encoding="utf-8",
                )
                (peers_dir / "sd.env").write_text(
                    f"AMM_PEER_HOSTNAME=100.104.53.92\nAMM_PEER_USER=julian\nAMM_PEER_SSH_PORT=22\n"
                    f"AMM_PEER_LOCAL_PORT={sd_port}\nAMM_PEER_REMOTE_PORT=8765\nAMM_PEER_ROLE=peer\n",
                    encoding="utf-8",
                )
                client_cfg = tmp_path / ".config/amm/client.json"
                client_cfg.write_text(json.dumps({"hub": "venge", "mode": "client"}), encoding="utf-8")

                env = dict(
                    os.environ,
                    HOME=str(tmp_path),
                    XDG_CONFIG_HOME=str(tmp_path / ".config"),
                    WPTC_STATE_DIR=str(tmp_path / "ptc-state"),
                    AMM_PEERS_DIR=str(peers_dir),
                    AMM_CLIENT_CONFIG=str(client_cfg),
                    AMM_MCP_USAGE_LOG=str(tmp_path / "mcp-usage.jsonl"),
                    PATH=f"{local_bin}:{os.environ.get('PATH', '')}",
                )
                code = """
fleet, matrix, presets = ptc.call_many([
    ("amm", "amm_fleet_status", {"force": True}),
    ("amm", "amm_fleet_models_matrix", {}),
    ("amm", "amm_quick_presets", {}),
])
occs = ptc.call_many([
    ("amm", "amm_gpu_occupancy", {"target": n["name"]})
    for n in fleet["nodes"] if n["online"]
])
denied = False
try:
    ptc.call("amm", "amm_load_llm", model="qwen/qwen3.8-27b")
except (PermissionError, RuntimeError) as exc:
    denied = "PTC read-only gate denied amm/amm_load_llm" in str(exc)
print(json.dumps({
    "hub": fleet["hub"],
    "online": sorted(n["name"] for n in fleet["nodes"] if n["online"]),
    "occ_targets": sorted(o["target"] for o in occs),
    "matrix_total": matrix["total_models"],
    "preset_keys": [p["key"] for p in presets],
    "mutation_denied": denied,
}))
"""
                r = subprocess.run(
                    [str(wptc_path), "run", "-c", code],
                    env=env, capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(r.returncode, 0, f"wptc run failed: stdout={r.stdout}\nstderr={r.stderr}")
                out = json.loads(r.stdout.strip())
                self.assertEqual(out["hub"], "venge")
                self.assertEqual(out["online"], ["sd", "venge"])
                self.assertEqual(out["occ_targets"], ["sd", "venge"])
                self.assertEqual(out["matrix_total"], 1)
                self.assertEqual(out["preset_keys"], ["z-image"])
                self.assertTrue(out["mutation_denied"])
        finally:
            hub_srv.shutdown()
            hub_srv.server_close()
            sd_srv.shutdown()
            sd_srv.server_close()


if __name__ == "__main__":
    unittest.main()
