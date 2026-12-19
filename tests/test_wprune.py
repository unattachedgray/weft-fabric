"""wprune counts real skill opens, not mentions, and never edits."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / "tools" / "wprune"


def line(**kw):
    return json.dumps(kw) + "\n"


class Wprune(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        for name in ("alpha", "beta", "gamma"):
            d = self.home / ".claude/skills" / name
            d.mkdir(parents=True)
            (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {'x' * 100}\n---\nbody\n")

    def put(self, rel, text):
        p = self.home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def run_tool(self, *args):
        r = subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True,
                           env={**os.environ, "HOME": str(self.home), "PATH": "/usr/bin:/bin"})
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_counts_opens_in_each_cli(self):
        use = {"type": "assistant", "content": [{"type": "tool_use", "name": "Skill", "input": {"skill": "p:alpha"}}]}
        talk = {"type": "user", "text": "see ~/.claude/skills/beta/SKILL.md"}
        self.put(".claude/projects/p/a.jsonl", line(**use) + line(**use) + line(**talk))
        self.put(".codex/sessions/2026/r.jsonl",
                 line(type="response_item", payload={"type": "message", "text": "skills/gamma/SKILL.md"}) +
                 line(type="response_item", payload={"type": "custom_tool_call", "input": "cat ~/.codex/skills/beta/SKILL.md"}))
        self.put(".gemini/antigravity-cli/brain/x/.system_generated/logs/transcript_full.jsonl",
                 line(tool_calls=[{"name": "read_file", "args": {"Path": "/h/skills/alpha/SKILL.md"}}]))
        got = json.loads(self.run_tool("skills", "--json"))["usage"]
        self.assertEqual(got["claude"]["counts"], {"alpha": 1})
        self.assertEqual(got["codex"]["counts"], {"beta": 1})
        self.assertEqual(got["agy"]["counts"], {"alpha": 1})

    def test_audit_session_is_not_use(self):
        many = " ".join(f"skills/s{i}/SKILL.md" for i in range(20))
        self.put(".codex/sessions/r.jsonl", line(payload={"type": "function_call"}, type="response_item", x=many))
        self.assertEqual(json.loads(self.run_tool("skills", "--json"))["usage"]["codex"]["counts"], {})

    def test_measure_follows_imports_and_skips_disabled_skills(self):
        self.put("shared.md", "s" * 500)
        self.put(".claude/CLAUDE.md", "@~/shared.md\n" .replace("~", str(self.home)))
        self.put(".claude/settings.json", json.dumps({"skillOverrides": {"beta": "off"}}))
        size = json.loads(self.run_tool("measure", "--json"))["clis"]["claude"]
        self.assertGreater(size["instructions"], 500)
        self.assertEqual((size["skills"], size["descriptions"]), (2, 200))
        self.assertEqual(self.run_tool("measure", "--if-due", "7"), "")
        rows = (self.home / ".local/state/weft/prune.jsonl").read_text().splitlines()
        self.assertEqual(len(rows), 1)

    def test_stored_finds_archived_skills_by_what_they_do(self):
        self.put(".config/agents/skill-archive/from-x/old/SKILL.md",
                 "---\nname: old\ndescription: Sorts film libraries. Use when asked.\n---\n")
        self.put(".config/agents/skill-archive/from-x/old/sub/SKILL.md", "---\nname: inner\ndescription: film\n---\n")
        out = self.run_tool("stored", "film")
        self.assertIn("from-x/old/SKILL.md", out)
        self.assertNotIn("sub/SKILL.md", out)
        self.assertIn("nothing stored", self.run_tool("stored", "zzz-none"))


if __name__ == "__main__":
    unittest.main()
