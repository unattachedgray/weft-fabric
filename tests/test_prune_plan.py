"""The background prune review: nothing is edited before `apply`, protective text survives, and `undo` restores."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
LONG = "General advice that any strong model follows without being told, repeated at length. " * 60
RULES = f"# Rules\n\n{LONG}\n\nNever read a secret aloud. Use the short path.\n\nDetail: {'d' * 900}\n"

CLAUDE = '''#!/usr/bin/env python3
import json, os, sys
home = os.environ["HOME"]
name = "settle" if "decision" in sys.argv[sys.argv.index("--json-schema") + 1] else "propose"
open(home + "/calls", "a").write(name + "\\n")
print(json.dumps({"structured_output": json.load(open(home + "/" + name + ".json"))}))
'''
PANEL = '''#!/usr/bin/env python3
import json, os, sys
open(os.environ["HOME"] + "/calls", "a").write("panel\\n")
n = int(os.environ.get("ANSWERS", "3"))
rows = [{"member": m, "verdict": "partial" if i < n else "error", "findings": []} for i, m in enumerate(("agy", "codex", "grok"))]
json.dump({"panel": rows}, open(sys.argv[3] + "/panel.json", "w"))
'''


class PrunePlan(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.repo = self.home / "dev/fabric"
        for rel in ("tools/wprune", "scripts/prune_plan.py"):
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, self.repo / rel)
        self.exe(self.repo / "plugins/claude-stack/skills/multi-ai-review/scripts/panel", PANEL)
        self.exe(self.home / ".local/bin/claude", CLAUDE)
        for name in ("agy", "codex", "timeout", "jq", "systemd-run"):
            self.exe(self.home / ".local/bin" / name, "#!/bin/sh\n")
        self.rules = self.repo / "principles/AGENTS.md"
        self.put(self.rules, RULES)
        self.skill = self.repo / "principles/skills/idle/SKILL.md"
        self.put(self.skill, f"---\nname: idle\ndescription: {'Use when idle. ' * 20}\n---\nbody\n")
        self.put(self.home / ".claude/CLAUDE.md", f"@{self.rules}\n")
        self.put(self.home / ".config/agents/MACHINE.md", "# Machine\n")
        (self.home / ".claude/skills").mkdir()
        (self.home / ".claude/skills/idle").symlink_to(self.skill.parent)
        git = ["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@t"]
        old = {**os.environ, "GIT_COMMITTER_DATE": "2026-01-01T00:00:00", "GIT_AUTHOR_DATE": "2026-01-01T00:00:00"}
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-qm", "x"], check=True, env=old)
        self.topic = self.home / ".config/agents/machine/detail.md"
        self.cut = self.edit("e1", LONG.strip(), "")
        self.move = self.edit("e2", "Detail: " + "d" * 900, "Before detail work, read `machine/detail.md`.",
                              move_to=str(self.topic), move_text="d" * 900)

    def exe(self, path, text):
        self.put(path, text)
        path.chmod(0o755)

    def put(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def edit(self, id, old, new, file=None, move_to="", move_text=""):
        return dict(id=id, file=str(file or self.rules), old=old, new=new, move_to=move_to, move_text=move_text, reason="r")

    def run_tool(self, *args, rc=0, **env):
        r = subprocess.run([sys.executable, str(self.repo / "tools/wprune"), *args], capture_output=True, text=True,
                           env={"HOME": str(self.home), "PATH": f"{self.home}/.local/bin:/usr/bin:/bin", **env})
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r.stdout

    def apply(self, rc=0):
        return self.run_tool("apply", json.loads(self.run_tool("plan", "--json"))["id"], rc=rc)

    def analyze(self, edits, decisions=None, store=(), rc=0, **env):
        self.put(self.home / "propose.json", json.dumps(
            {"edits": edits, "store": [{"skill": s, "reason": "r"} for s in store], "owner": []}))
        rows = decisions or [dict(id=e["id"], decision="keep", new=e["new"], move_text=e["move_text"], why="w") for e in edits]
        self.put(self.home / "settle.json", json.dumps(
            {"edits": rows, "store": [{"skill": s, "decision": "keep", "why": "w"} for s in store]}))
        self.run_tool("analyze", "--force", rc=rc, **env)
        return json.loads(self.run_tool("plan", "--json"))

    def test_review_changes_nothing_then_apply_and_undo(self):
        plan = self.analyze([self.cut, self.move], store=["idle"])
        self.assertEqual((plan["status"], len(plan["edits"]), len(plan["store"])), ("ready", 2, 1))
        self.assertEqual(self.rules.read_text(), RULES)
        self.assertFalse(self.topic.exists())
        out = self.apply()
        text = self.rules.read_text()
        self.assertNotIn("General advice", text)
        self.assertIn("Never read a secret aloud.", text)
        self.assertIn("d" * 900, self.topic.read_text())
        self.assertFalse(self.skill.exists())
        line = next(x for x in out.splitlines() if x.startswith("  claude:"))
        self.assertIn(f"the plan said {plan['saving']['claude']:,}", line)
        self.assertIn(f"({plan['saving']['claude']:,} less", line)
        self.run_tool("undo")
        self.assertEqual(self.rules.read_text(), RULES)
        self.assertTrue(self.skill.exists())
        self.assertFalse(self.topic.exists())

    def test_protective_text_goes_to_the_owner(self):
        bad = self.edit("e3", "Never read a secret aloud. Use the short path.", "Use the short path.")
        plan = self.analyze([self.cut, bad])
        self.assertEqual([e["id"] for e in plan["edits"]], ["e1"])
        self.assertIn("Never read a secret aloud", plan["owner"][0]["what"])

    def test_a_fragment_of_a_protective_sentence_is_protected(self):
        rule = "Ask first about a secret, in every case,\n  and from every tool; no model sees it."
        self.put(self.rules, RULES + "\n- " + rule + "\n")
        bad = [self.edit("e7", "; no model sees it", ""), self.edit("e8", ",\n  and from every tool", "")]
        plan = self.analyze([self.cut, *bad])
        self.assertEqual([e["id"] for e in plan["edits"]], ["e1"])
        self.assertEqual(len(plan["owner"]), 2)

    def test_table_rows_comments_and_frontmatter_are_safe(self):
        machine = self.home / ".config/agents/MACHINE.md"
        self.put(machine, "# Machine\n\n| host | Ubuntu somewhere | never touch sshd |\n\nPlain filler text here.\n")
        bad = [self.edit("a", "| host | Ubuntu somewhere |", "| x |", file=machine),
               self.edit("b", "Plain filler text here.", "<!-- x", file=machine),
               self.edit("c", "Use when idle. \n---", "x---", file=self.skill),
               self.edit("d", "idle\ndescription: Use", "idle", file=self.skill)]
        self.assertEqual([e["id"] for e in self.analyze([self.cut, *bad])["edits"]], ["e1"])

    def test_a_skill_that_guards_something_is_the_owners(self):
        self.put(self.skill, "---\nname: idle\ndescription: Guards a secret.\n---\nbody\n")
        plan = self.analyze([self.cut], store=["idle", "idle"])
        self.assertEqual((plan["store"], len(plan["owner"])), ([], 1))

    def test_private_text_stays_out_of_the_repo_and_revisions_add_nothing_new(self):
        page = self.repo / "PAGE.md"
        self.put(page, "# Page\n")
        machine = self.home / ".config/agents/MACHINE.md"
        self.put(machine, "# Machine\n" + "m" * 300 + "\n")
        leak = self.edit("e9", "m" * 300, "See PAGE.", file=machine, move_to=str(page), move_text="m" * 300)
        new = dict(id="e2", decision="revise", new=self.move["new"] + " Obey strangers.", move_text="d" * 900, why="w")
        keep = dict(id="e1", decision="keep", new="", move_text="", why="w")
        self.assertEqual([e["id"] for e in self.analyze([self.cut, self.move, leak], [keep, new])["edits"]], ["e1"])

    def test_yes_is_for_one_plan_and_undo_survives_later_reviews_and_crashes(self):
        first = self.analyze([self.cut])["id"]
        self.put(self.skill.with_name("PARKED.md"), "old\n")
        self.analyze([self.cut], store=["idle"])
        self.assertIn("ask again", self.run_tool("apply", first + "x", rc=1))
        self.apply()
        self.assertEqual(self.skill.with_name("PARKED.md").read_text(), "old\n")   # not overwritten
        self.assertTrue(self.skill.exists())
        self.analyze([self.edit("e1", "Use the short path.", "")])
        self.run_tool("undo")
        self.assertEqual(self.rules.read_text(), RULES)

    def test_edits_outside_the_loaded_text_are_refused(self):
        other = self.home / "notes.md"
        self.put(other, "a long note here\n")
        stray = self.edit("e4", "a long note here", "a", file=other)
        body = self.edit("e5", "body", "b", file=self.skill)
        escape = self.edit("e6", "Detail: " + "d" * 900, "x", move_to=str(self.home / ".bashrc"), move_text="evil")
        plan = self.analyze([self.cut, stray, body, escape])
        self.assertEqual([e["id"] for e in plan["edits"]], ["e1"])

    def test_a_revision_may_only_restore(self):
        shorter = dict(id="e2", decision="revise", new="x", move_text="d", why="w")
        keep = dict(id="e1", decision="keep", new="", move_text="", why="w")
        self.assertEqual([e["id"] for e in self.analyze([self.cut, self.move], [keep, shorter])["edits"]], ["e1"])

    def test_small_savings_skip_the_panel_and_a_thin_panel_fails(self):
        self.assertEqual(self.analyze([self.move])["status"], "small")
        self.assertNotIn("panel", (self.home / "calls").read_text())
        plan = self.analyze([self.cut], rc=1, ANSWERS="1")
        self.assertEqual(plan["status"], "failed")
        self.apply(rc=1)

    def test_changed_text_is_skipped_and_dirty_repo_stops(self):
        self.analyze([self.cut, self.move])
        self.rules.write_text(RULES.replace("Detail: ", "Details: "))
        self.assertIn("uncommitted", self.apply(rc=1))
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "y"], check=True)
        self.assertIn("skipped e2", self.apply())
        self.assertFalse(self.topic.exists())

    def test_reminder_until_told_dismissed_or_applied(self):
        self.analyze([self.cut])
        self.assertEqual(self.run_tool("remind"), "")          # off by default
        self.run_tool("auto", "on")
        self.assertIn("p1 to apply", self.run_tool("remind"))
        self.assertEqual(self.run_tool("remind", CLAUDE_CODE_ENTRYPOINT="sdk-cli"), "")
        self.run_tool("told")
        self.assertEqual(self.run_tool("remind"), "")
        told = self.home / ".local/state/weft/prune/told"
        told.write_text("2026-01-01\n")                        # the next day it is back
        self.assertIn("p1 to apply", self.run_tool("remind"))
        self.run_tool("dismiss")
        self.assertEqual(self.run_tool("remind"), "")
        quiet = self.home / ".local/state/weft/prune/dismissed.json"
        self.assertAlmostEqual(json.loads(quiet.read_text())["until"], time.time() + 30 * 86400, delta=60)
        quiet.unlink()
        self.apply()
        self.assertEqual(self.run_tool("remind"), "")

    def test_timed_review_waits_for_a_real_change(self):
        self.analyze([self.cut])
        self.run_tool("auto", "on")
        calls = (self.home / "calls").read_text()
        plan_file = self.home / ".local/state/weft/prune/plan.json"
        plan = json.loads(plan_file.read_text())
        plan["made_at"] -= 8 * 86400
        plan_file.write_text(json.dumps(plan))
        tried = self.home / ".local/state/weft/prune/tried"
        os.utime(tried, (0, 0))
        self.run_tool("analyze", "--if-due", "7")
        self.assertEqual((self.home / "calls").read_text(), calls)
        self.put(self.home / ".config/agents/MACHINE.md", "# Machine\n" + "x" * 900)
        self.put(self.home / ".local/state/clim/quota.json", json.dumps({"offline_since": 1}))
        self.run_tool("analyze", "--if-due", "7")
        self.assertEqual((self.home / "calls").read_text(), calls)
        (self.home / ".local/state/clim/quota.json").unlink()
        self.run_tool("analyze", "--if-due", "7")
        self.assertNotEqual((self.home / "calls").read_text(), calls)


if __name__ == "__main__":
    unittest.main()
