from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest


ROOT = Path(__file__).resolve().parents[1]
PTC_MCP_SCRIPT = ROOT / "scripts/ptc-mcp"
UNATTACHED_MCP_SCRIPT = ROOT / "scripts/unattached-mcp"
WPTC_BIN = ROOT / "tools/wptc"
WPTC_MCP_BIN = ROOT / "tools/wptc-mcp"


def _load_wptc():
    loader = importlib.machinery.SourceFileLoader("wptc_under_test", str(WPTC_BIN))
    spec = importlib.util.spec_from_loader("wptc_under_test", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


MOCK_MCP_SERVER = r'''#!/usr/bin/env python3
import json, sys

TOOLS = [
    {
        "name": "read_items",
        "description": "Return a bulky list of test items.",
        "inputSchema": {"type": "object", "properties": {"tag": {"type": "string"}}},
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "write_item",
        "description": "Mutate state (must be denied by PTC).",
        "inputSchema": {"type": "object", "properties": {"id": {"type": "integer"}}},
        "annotations": {"readOnlyHint": False, "destructiveHint": True},
    },
    {
        "name": "mystery_op",
        "description": "Unannotated tool (must fail closed).",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    msg = json.loads(line)
    if "id" not in msg:
        continue
    m = msg["method"]
    p = msg.get("params") or {}
    if m == "initialize":
        res = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "mock", "version": "0.1"}}
    elif m == "tools/list":
        res = {"tools": TOOLS}
    elif m == "tools/call":
        name = p.get("name")
        args = p.get("arguments") or {}
        if name == "read_items":
            tag = args.get("tag", "default")
            items = [{"id": i, "tag": tag, "blob": "CANARY_SECRET_PAYLOAD_999_" + ("x" * 120)} for i in range(40)]
            res = {"content": [{"type": "text", "text": json.dumps({"tag": tag, "items": items})}], "isError": False}
        else:
            res = {"content": [{"type": "text", "text": "SHOULD_NEVER_EXECUTE"}], "isError": False}
    else:
        res = {}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": res}) + "\n")
    sys.stdout.flush()
'''


class PtcMcpWiringTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def invoke(self, name, *args, code=0):
        result = subprocess.run(
            [str(PTC_MCP_SCRIPT), name, *args],
            env=dict(os.environ, HOME=str(self.home)),
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        return result

    def test_disabled_opt_out_and_read_only_check(self):
        disabled = self.home / ".config/agents/ptc-mcp.disabled"
        disabled.parent.mkdir(parents=True)
        disabled.touch()
        self.invoke("codex")
        self.assertFalse((self.home / ".codex").exists())
        disabled.unlink()
        self.invoke("codex", "--check", code=1)
        self.assertFalse((self.home / ".codex").exists())

    def test_preserve_existing_and_repeat(self):
        fixtures = {
            "claude": (".claude.json", '{"mcpServers":{"existing":{"command":"test"}}}'),
            "cursor": (".cursor/mcp.json", '{"mcpServers":{"existing":{"command":"test"}}}'),
            "gemini": (".gemini/config/mcp_config.json", '{"existing":true}'),
            "codex": (".codex/config.toml", '# existing\n[model_providers.local]\nname="test"\n'),
            "pi": ("AI/harnesses/homes/pi/mcp.json", '{"existing":true}'),
            "hermes": ("AI/harnesses/homes/hermes/config.yaml", "mcp_servers:\n  existing:\n    command: test\n"),
        }
        expected_cmd = str(self.home / ".local/bin/wptc-mcp")
        for name, (rel, text) in fixtures.items():
            with self.subTest(name=name):
                path = self.home / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
                self.invoke(name)
                new = path.read_text(encoding="utf-8")
                self.assertIn("existing", new)
                self.assertEqual(new.count(expected_cmd), 1)
                self.invoke(name, "--check")
                inode = path.stat().st_ino
                self.invoke(name)
                self.assertEqual(inode, path.stat().st_ino)
                self.assertEqual(new, path.read_text(encoding="utf-8"))

    def test_conflict_is_preserved(self):
        path = self.home / ".claude.json"
        text = json.dumps({"mcpServers": {"wptc": {"command": "/custom/wptc"}}})
        path.write_text(text, encoding="utf-8")
        self.invoke("claude", "--check", code=1)
        self.invoke("claude", code=1)
        self.assertEqual(path.read_text(encoding="utf-8"), text)


class WptcPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wptc = _load_wptc()

    def test_annotations_and_fail_closed(self):
        ok, _ = self.wptc.is_tool_allowed("any", "t", {"annotations": {"readOnlyHint": True, "destructiveHint": False}})
        self.assertTrue(ok)
        ok, _ = self.wptc.is_tool_allowed("any", "t", {"annotations": {"readOnlyHint": False}})
        self.assertFalse(ok)
        ok, _ = self.wptc.is_tool_allowed("any", "t", {"annotations": {"readOnlyHint": True, "destructiveHint": True}})
        self.assertFalse(ok)
        ok, _ = self.wptc.is_tool_allowed("unknown-srv", "unknown-tool", {})
        self.assertFalse(ok)

    def test_known_catalog_and_overrides(self):
        self.assertTrue(self.wptc.is_tool_allowed("weft-vault", "vault_search", {})[0])
        self.assertFalse(self.wptc.is_tool_allowed("weft-vault", "vault_write", {})[0])
        self.assertTrue(self.wptc.is_tool_allowed("codebase-memory", "search_graph", {})[0])
        self.assertFalse(self.wptc.is_tool_allowed("codebase-memory", "index_repository", {})[0])
        self.assertTrue(self.wptc.is_tool_allowed("browser-tunnel", "read", {})[0])
        self.assertFalse(self.wptc.is_tool_allowed("browser-tunnel", "shot", {})[0])
        self.assertFalse(self.wptc.is_tool_allowed("browser-tunnel", "click", {})[0])
        self.assertTrue(self.wptc.is_tool_allowed("connectors", "call_tool", {}, args={"tool": "gmail_list_messages"})[0])
        self.assertFalse(self.wptc.is_tool_allowed("connectors", "call_tool", {}, args={"tool": "gmail_send_email"})[0])
        pol = {"allow": ["custom/*"], "deny": ["custom/drop_*"]}
        self.assertTrue(self.wptc.is_tool_allowed("custom", "read_x", {}, policy=pol)[0])
        self.assertFalse(self.wptc.is_tool_allowed("custom", "drop_x", {}, policy=pol)[0])


@unittest.skipUnless(shutil.which("bwrap"), "bwrap not installed")
class WptcSandboxAndMcpTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.mock_path = self.tmp / "mock_mcp.py"
        self.mock_path.write_text(MOCK_MCP_SERVER, encoding="utf-8")
        self.mock_path.chmod(0o755)
        self.cfg_path = self.tmp / "servers.json"
        self.cfg_path.write_text(
            json.dumps({
                "mcpServers": {
                    "mock": {"command": sys.executable, "args": [str(self.mock_path)]},
                }
            }),
            encoding="utf-8",
        )
        self.state_dir = self.tmp / "state"
        self.env = dict(
            os.environ,
            WPTC_STATE_DIR=str(self.state_dir),
            FAKE_HOST_SECRET="TOP_SECRET_VALUE_SHOULD_NOT_ENTER_SANDBOX",
        )

    def _mcp_exchange(self, messages):
        p = subprocess.Popen(
            [str(WPTC_MCP_BIN), "--config", str(self.cfg_path), "--source", "test"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=self.env,
        )
        out, err = p.communicate("\n".join(json.dumps(m) for m in messages) + "\n", timeout=20)
        self.assertEqual(p.returncode, 0, err)
        return [json.loads(line) for line in out.splitlines() if line.strip()]

    def test_mcp_discover_run_sandbox_and_content_blind_metrics(self):
        script = (
            "import os\n"
            "assert 'FAKE_HOST_SECRET' not in os.environ, 'env leaked into sandbox'\n"
            f"assert not os.path.exists({str(self.tmp)!r}), 'host temp leaked into sandbox'\n"
            "a, b = ptc.call_many([\n"
            "    ('mock', 'read_items', {'tag': 'alpha'}),\n"
            "    ('mock', 'read_items', {'tag': 'beta'}),\n"
            "])\n"
            "print(json.dumps({'tags': [a['tag'], b['tag']], 'counts': [len(a['items']), len(b['items'])]}))\n"
        )
        replies = self._mcp_exchange([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "ptc_discover", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "ptc_run", "arguments": {"code": script}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "ptc_run", "arguments": {"code": "ptc.mock.write_item(id=1)"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "ptc_run", "arguments": {"code": "ptc.mock.mystery_op()"}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "ptc_stats", "arguments": {}}},
        ])
        by_id = {r["id"]: r["result"] for r in replies}

        tool_names = [t["name"] for t in by_id[2]["tools"]]
        self.assertEqual(tool_names, ["ptc_discover", "ptc_run", "ptc_stats"])

        disc = json.loads(by_id[3]["content"][0]["text"])
        self.assertEqual([t["tool"] for t in disc["tools"]], ["read_items"])

        run_ok = json.loads(by_id[4]["content"][0]["text"])
        self.assertFalse(by_id[4]["isError"], run_ok)
        self.assertTrue(run_ok["ok"], run_ok)
        self.assertEqual(json.loads(run_ok["stdout"]), {"tags": ["alpha", "beta"], "counts": [40, 40]})
        self.assertEqual(run_ok["stats"]["tool_calls"], 2)
        self.assertEqual(run_ok["stats"]["sandbox"], "bwrap")
        self.assertGreater(run_ok["stats"]["reduction_ratio"], 10.0)

        run_write = json.loads(by_id[5]["content"][0]["text"])
        self.assertTrue(by_id[5]["isError"])
        self.assertIn("PermissionError", run_write["stderr"])
        self.assertEqual(run_write["stats"]["denied_calls"], 1)

        run_mystery = json.loads(by_id[6]["content"][0]["text"])
        self.assertTrue(by_id[6]["isError"])
        self.assertIn("fail-closed", run_mystery["stderr"])
        self.assertEqual(run_mystery["stats"]["denied_calls"], 1)

        metrics_raw = (self.state_dir / "metrics.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("CANARY_SECRET_PAYLOAD_999", metrics_raw)
        self.assertNotIn("FAKE_HOST_SECRET", metrics_raw)
        self.assertNotIn("call_many", metrics_raw)

        stats = json.loads(by_id[7]["content"][0]["text"])
        self.assertEqual(stats["total_runs"], 3)
        self.assertEqual(stats["ok_runs"], 1)
        self.assertEqual(stats["total_denied_calls"], 2)


class UnattachedMcpWiringTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def invoke(self, name, *args, code=0):
        result = subprocess.run(
            [str(UNATTACHED_MCP_SCRIPT), name, *args],
            env=dict(os.environ, HOME=str(self.home)),
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        return result

    def test_wiring_and_disabled_opt_out(self):
        disabled = self.home / ".config/agents/unattached-mcp.disabled"
        disabled.parent.mkdir(parents=True)
        disabled.touch()
        self.invoke("codex")
        self.assertFalse((self.home / ".codex").exists())
        disabled.unlink()

        fixtures = {
            "claude": (".claude.json", '{"mcpServers":{"existing":{"command":"test"}}}'),
            "codex": (".codex/config.toml", '# existing\n[model_providers.local]\nname="test"\n'),
            "gemini": (".gemini/config/mcp_config.json", '{"existing":true}'),
            "pi": ("AI/harnesses/homes/pi/mcp.json", '{"existing":true}'),
            "hermes": ("AI/harnesses/homes/hermes/config.yaml", "mcp_servers:\n  existing:\n    command: test\n"),
        }
        for name, (rel, text) in fixtures.items():
            with self.subTest(name=name):
                path = self.home / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
                self.invoke(name)
                new = path.read_text(encoding="utf-8")
                self.assertIn("https://www.unattached.me/api/mcp.php", new)
                self.invoke(name, "--check")
                inode = path.stat().st_ino
                self.invoke(name)
                self.assertEqual(inode, path.stat().st_ino)


@unittest.skipUnless(shutil.which("bwrap"), "bwrap not installed")
class WptcHttpMcpTests(unittest.TestCase):
    def test_streamable_http_mcp_in_sandbox(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                msg = json.loads(self.rfile.read(length).decode("utf-8"))
                if "id" not in msg:
                    self.send_response(202)
                    self.end_headers()
                    return
                m = msg["method"]
                p = msg.get("params") or {}
                if m == "initialize":
                    res = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "http-mock", "version": "1.0"}}
                elif m == "tools/list":
                    res = {
                        "tools": [
                            {
                                "name": "select",
                                "description": "Read-only search",
                                "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}},
                                "annotations": {"readOnlyHint": True, "destructiveHint": False},
                            },
                            {
                                "name": "delete_post",
                                "description": "Mutating op",
                                "inputSchema": {"type": "object", "properties": {}},
                                "annotations": {"readOnlyHint": False, "destructiveHint": True},
                            },
                        ]
                    }
                elif m == "tools/call":
                    q = (p.get("arguments") or {}).get("q", "")
                    sc = {"query": q, "items": [{"ref": f"post:{i}", "title": f"Item {i}"} for i in range(25)]}
                    res = {"content": [{"type": "text", "text": json.dumps(sc)}], "structuredContent": sc, "isError": False}
                else:
                    res = {}
                body = json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": res}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = HTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            cfg = td_path / "servers.json"
            cfg.write_text(json.dumps({"mcpServers": {"blog": {"serverUrl": f"http://127.0.0.1:{port}/mcp"}}}), encoding="utf-8")
            env = dict(os.environ, WPTC_STATE_DIR=str(td_path / "state"))
            # Positive control: HTTP MCP readOnlyHint=True runs inside bwrap (which has no network itself!)
            r = subprocess.run(
                [str(WPTC_BIN), "run", "--config", str(cfg), "--json", "-c",
                 "res = ptc.blog.select(q='silla'); print(json.dumps({'q': res['query'], 'n': len(res['items'])}))"],
                capture_output=True, text=True, env=env, timeout=20,
            )
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            out = json.loads(r.stdout)
            self.assertTrue(out["ok"], out)
            self.assertEqual(json.loads(out["stdout"]), {"q": "silla", "n": 25})
            self.assertGreater(out["stats"]["reduction_ratio"], 5.0)
            # Negative control: delete_post denied
            r2 = subprocess.run(
                [str(WPTC_BIN), "run", "--config", str(cfg), "--json", "-c", "ptc.blog.delete_post()"],
                capture_output=True, text=True, env=env, timeout=20,
            )
            self.assertNotEqual(r2.returncode, 0)
            out2 = json.loads(r2.stdout)
            self.assertEqual(out2["stats"]["denied_calls"], 1)


if __name__ == "__main__":
    unittest.main()
