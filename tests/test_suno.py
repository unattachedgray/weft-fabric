import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/suno-mcp'


class SunoTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.marker = self.home / '.config/agents/suno-mcp.enabled'
        self.marker.parent.mkdir(parents=True)
        self.marker.touch()

    def invoke(self, name, *args, code=0):
        result = subprocess.run([SCRIPT, name, *args], env=dict(os.environ, HOME=str(self.home)),
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stderr)
        return result

    def test_no_opt_in_and_read_only_check(self):
        self.marker.unlink()
        self.invoke('codex')
        self.marker.touch()
        self.invoke('codex', '--check', code=1)
        self.assertFalse((self.home / '.codex').exists())

    def test_preserve_existing_and_repeat(self):
        fixtures = {
            'cursor': ('.cursor/mcp.json', '{"mcpServers":{"existing":{"command":"test"}}}'),
            'gemini': ('.gemini/config/mcp_config.json', '{"existing":true}'),
            'codex': ('.codex/config.toml', '# existing\n[model_providers.local]\nname="test"\n'),
            'pi': ('AI/harnesses/homes/pi/mcp.json', '{"existing":true}'),
            'hermes': ('AI/harnesses/homes/hermes/config.yaml', 'mcp_servers:\n  existing:\n    command: test\n'),
        }
        for name, (rel, text) in fixtures.items():
            with self.subTest(name=name):
                path = self.home / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
                self.invoke(name)
                new = path.read_text()
                self.assertIn('existing', new)
                self.assertEqual(new.count('https://api.suno.com/mcp'), 1)
                self.invoke(name, '--check')
                inode = path.stat().st_ino
                self.invoke(name)
                self.assertEqual(inode, path.stat().st_ino)
                self.assertEqual(new, path.read_text())

    def test_conflict_is_preserved(self):
        path = self.home / '.claude.json'
        text = json.dumps({'mcpServers': {'suno': {'url': 'https://example.org/mcp'}}})
        path.write_text(text)
        self.invoke('claude', '--check', code=1)
        self.invoke('claude', code=1)
        self.assertEqual(path.read_text(), text)
