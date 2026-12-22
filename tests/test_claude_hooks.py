from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / "hooks" / "claude" / "guard-bash"
BRIEF = ROOT / "hooks" / "claude" / "session-brief"
WIRE = ROOT / "scripts" / "claude-wire-hooks"
CHECKS = ROOT / "scripts" / "commit-checks"

# Built at run time so this file holds no credential-shaped literal.
FAKE_TOKEN = "ghp_" + "A1b2C3d4E" * 4


def fake_bin(folder: Path, name: str, body: str) -> None:
    path = folder / name
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(0o755)


def make_repo(folder: Path) -> Path:
    repo = folder / "repo"
    repo.mkdir()
    for args in (["init", "-q"], ["config", "user.email", "t@example.invalid"], ["config", "user.name", "t"]):
        subprocess.run(["git", *args], cwd=repo, check=True)
    (repo / "README.md").write_text("Run tools/widget to start.\n")
    (repo / "tools").mkdir()
    (repo / "tools" / "widget").write_text("echo one\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "first"], cwd=repo, check=True)
    return repo


class GuardBashTests(unittest.TestCase):
    def guard(self, command: str, cwd: str = "/", path_prefix: str | None = None) -> dict:
        env = dict(os.environ)
        if path_prefix:
            env["PATH"] = path_prefix + os.pathsep + env["PATH"]
        r = subprocess.run(
            [str(GUARD)],
            input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd}),
            env=env, capture_output=True, text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else {}

    def test_desktop_capture_asks_every_route(self):
        for command in (
            "grim /tmp/x.png",
            "cd /tmp && spectacle -b -n -o shot.png",
            "sleep 1; /usr/bin/gnome-screenshot -f a.png",
            "DISPLAY=:0 timeout 5 import -window root a.png",
            "import shot.jpg",
            "gdbus call --session --dest org.freedesktop.portal.Desktop "
            "--method org.freedesktop.portal.Screenshot.Screenshot '' {}",
            "ffmpeg -f x11grab -i :0 out.mp4",
        ):
            self.assertEqual(self.guard(command).get("permissionDecision"), "ask", command)

    def test_lookalikes_pass_untouched(self):
        for command in (
            "python3 -c 'import json; print(1)'",
            "python3 - <<'EOF'\nimport os\nprint(os.getcwd())\nEOF",
            "echo 'grim is a screenshot tool'",
            "grep -rn spectacle docs/",
            "grep -rn org.freedesktop.portal.Screenshot src/",
            "ls ~/.claude/skills/sudo-skill/bin/sudo-task",
        ):
            self.assertEqual(self.guard(command), {}, command)

    def test_sudo_is_denied_only_when_it_needs_a_password(self):
        with tempfile.TemporaryDirectory() as tmp:
            needs, free = Path(tmp) / "needs", Path(tmp) / "free"
            needs.mkdir(), free.mkdir()
            fake_bin(needs, "sudo", "exit 1")
            fake_bin(free, "sudo", "exit 0")
            denied = self.guard("cd /tmp && sudo dnf install x", path_prefix=str(needs))
            self.assertEqual(denied.get("permissionDecision"), "deny")
            self.assertIn("sudo-skill", denied["permissionDecisionReason"])
            self.assertEqual(self.guard("sudo dnf install x", path_prefix=str(free)), {})
            # A script body that mentions sudo is not a sudo call.
            heredoc = "cat > /tmp/job.sh <<'EOF'\nsudo dnf install x\nEOF"
            self.assertEqual(self.guard(heredoc, path_prefix=str(needs)), {})

    def test_commit_with_a_credential_is_denied_without_showing_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp))
            (repo / "conf.env").write_text(f"GH_TOKEN={FAKE_TOKEN}\n")
            # `git add && git commit` in one command: nothing is staged yet when the hook runs.
            out = self.guard("git add -A && git commit -m wip", cwd=str(repo))
            self.assertEqual(out.get("permissionDecision"), "deny")
            self.assertIn("conf.env:1", out["permissionDecisionReason"])
            self.assertNotIn(FAKE_TOKEN, json.dumps(out))
            # Reached through cd from another directory.
            out = self.guard(f"cd {repo} && git add -A && git commit -m wip", cwd=tmp)
            self.assertEqual(out.get("permissionDecision"), "deny")
            # Reached through a variable set in the same command, and through -C.
            out = self.guard(f"R={repo}; cd $R && git add -A && git commit -m wip", cwd="/")
            self.assertEqual(out.get("permissionDecision"), "deny")
            out = self.guard(f"git -C {repo} commit -am wip", cwd="/")
            self.assertEqual(out.get("permissionDecision"), "deny")

    def test_commit_names_docs_that_mention_changed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp))
            (repo / "tools" / "widget").write_text("echo two\n")
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
            out = self.guard("git commit -m change", cwd=str(repo))
            self.assertNotIn("permissionDecision", out)
            self.assertIn("README.md names tools/widget", out["additionalContext"])
            # Once the doc is in the commit there is nothing to say.
            (repo / "README.md").write_text("Run tools/widget to start. It prints two.\n")
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
            self.assertEqual(self.guard("git commit -m change", cwd=str(repo)), {})

    def test_commit_outside_a_repo_says_the_checks_did_not_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = self.guard("git commit -m x", cwd=tmp)
            self.assertIn("no secret scan or docs check ran", out["additionalContext"])

    def test_garbage_input_passes(self):
        r = subprocess.run([str(GUARD)], input="not json", capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, ""))


class CommitChecksTests(unittest.TestCase):
    def run_checks(self, repo: Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([str(CHECKS), *args], cwd=repo, capture_output=True, text=True)

    def test_secret_kinds_fire_and_ordinary_lines_do_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp))
            (repo / "a.txt").write_text(
                "API_KEY=" + "0123456789abcdef" * 2 + "\n"           # hex assignment
                + "-----BEGIN OPENSSH " + "PRIVATE KEY-----\n"       # private key header
                + "TOKEN_FILE=some_long_variable_name_v2_here\n"       # a name, not a value
                + "password: " + FAKE_TOKEN + "  # secret-scan: allow\n"
            )
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
            r = self.run_checks(repo, "secrets")
            self.assertEqual(r.returncode, 1)
            self.assertEqual([line.split(":")[1] for line in r.stdout.splitlines()], ["1", "2"])
            self.assertNotIn("0123456789abcdef", r.stdout + r.stderr)

    def test_clean_commit_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp))
            (repo / "a.txt").write_text("nothing here\n")
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
            self.assertEqual(self.run_checks(repo, "secrets").returncode, 0)

    def test_tty_lint_wants_a_guard_on_prompting_scripts(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp))
            (repo / "ask.sh").write_text("#!/usr/bin/env bash\nread -r -s -p 'Token: ' tok\n")
            (repo / "ok.sh").write_text("#!/usr/bin/env bash\n[ -t 0 ] || exit 1\nread -rsp 'Token: ' tok\n")
            (repo / "pipe.sh").write_text("#!/usr/bin/env bash\nwhile read -r line; do echo \"$line\"; done\n")
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
            r = self.run_checks(repo, "tty")
            self.assertEqual(r.returncode, 1)
            self.assertEqual(r.stdout.strip(), "ask.sh:2: prompts on stdin with no `[ -t 0 ]` guard")

    def test_outside_a_repo_is_an_error_not_a_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.run_checks(Path(tmp), "secrets").returncode, 2)


class SessionBriefTests(unittest.TestCase):
    def brief(self, body: str, source: str = "startup") -> str:
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin(Path(tmp), "wtask", body)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"])
            r = subprocess.run([str(BRIEF)], input=json.dumps({"source": source}),
                               env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout.strip() else ""

    def test_brief_is_handed_over_once_per_new_session(self):
        self.assertIn("WEFT_TASKS 3 active", self.brief("echo 'WEFT_TASKS 3 active'"))
        self.assertEqual(self.brief("echo 'WEFT_TASKS 3 active'", source="resume"), "")
        self.assertEqual(self.brief("echo 'WEFT_TASKS 3 active'", source="compact"), "")

    def test_failure_is_reported_not_silent(self):
        text = self.brief("echo 'ssh: connect to host venge: timed out' >&2; exit 255")
        self.assertIn("failed", text)
        self.assertIn("Run it yourself", text)


class WireHooksTests(unittest.TestCase):
    def run_script(self, home: Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([str(WIRE), *args], env=dict(os.environ, HOME=str(home)),
                              capture_output=True, text=True)

    def test_wires_once_and_leaves_other_hooks_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            settings = home / ".claude" / "settings.json"
            settings.parent.mkdir()
            theirs = {"hooks": [{"type": "command", "command": "echo theirs"}]}
            stale = {"hooks": [{"type": "command", "command": str(ROOT / "hooks" / "claude" / "retired")}]}
            settings.write_text(json.dumps({"theme": "dark", "hooks": {"SessionStart": [theirs], "Stop": [stale]}}))
            self.assertEqual(self.run_script(home, "--check").returncode, 1)
            self.assertIn("changed:", self.run_script(home).stdout)
            self.assertEqual(self.run_script(home, "--check").returncode, 0)
            self.assertEqual(self.run_script(home).stdout, "")   # idempotent
            data = json.loads(settings.read_text())
            self.assertEqual(data["theme"], "dark")
            self.assertEqual(data["hooks"]["SessionStart"][0], theirs)
            self.assertEqual(data["hooks"]["SessionStart"][1]["hooks"][0]["command"], str(BRIEF))
            self.assertEqual(data["hooks"]["PreToolUse"][0]["matcher"], "Bash")
            self.assertEqual(data["hooks"]["PreToolUse"][0]["hooks"][0]["command"], str(GUARD))
            self.assertNotIn("Stop", data["hooks"])               # a retired hook of ours is removed

    def test_missing_settings_file_is_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn("changed:", self.run_script(Path(tmp)).stdout)
            self.assertEqual(self.run_script(Path(tmp), "--check").returncode, 0)

    def test_unreadable_settings_are_refused_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / ".claude" / "settings.json"
            settings.parent.mkdir()
            settings.write_text("{ not json")
            self.assertEqual(self.run_script(Path(tmp)).returncode, 2)
            self.assertEqual(settings.read_text(), "{ not json")


class LocalModelGuardTests(unittest.TestCase):
    CHECKER = ROOT / "scripts" / "guard-bash-check"
    HERMES_GUARD = ROOT / "hooks" / "hermes" / "guard-bash"

    def test_raw_and_hermes_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin(Path(tmp), "sudo", "exit 1")
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"])

            raw_ask = subprocess.run(
                [str(self.CHECKER), "--format", "raw", "--command", "grim /tmp/x.png"],
                env=env, capture_output=True, text=True,
            )
            self.assertEqual(raw_ask.returncode, 0, raw_ask.stderr)
            self.assertEqual(json.loads(raw_ask.stdout)["decision"], "ask")

            hermes_deny = subprocess.run(
                [str(self.HERMES_GUARD)],
                input=json.dumps({"tool_name": "terminal", "tool_input": {"command": "sudo apt update"}, "cwd": "/tmp"}),
                env=env, capture_output=True, text=True,
            )
            self.assertEqual(hermes_deny.returncode, 0, hermes_deny.stderr)
            self.assertEqual(json.loads(hermes_deny.stdout)["action"], "block")

            hermes_ask = subprocess.run(
                [str(self.HERMES_GUARD)],
                input=json.dumps({"tool_name": "terminal", "tool_input": {"command": "grim /tmp/x.png"}, "cwd": "/tmp"}),
                env=env, capture_output=True, text=True,
            )
            self.assertEqual(hermes_ask.returncode, 0, hermes_ask.stderr)
            out = json.loads(hermes_ask.stdout)
            self.assertEqual(out["action"], "approve")
            self.assertEqual(out["rule_key"], "desktop-capture")

            hermes_other = subprocess.run(
                [str(self.HERMES_GUARD)],
                input=json.dumps({"tool_name": "read_file", "tool_input": {"command": "grim /tmp/x.png"}, "cwd": "/tmp"}),
                env=env, capture_output=True, text=True,
            )
            self.assertEqual((hermes_other.returncode, hermes_other.stdout), (0, ""))

    def test_codex_and_agy_never_answer_ask(self):
        for cli, payload in (
            ("codex", lambda c: {"tool_name": "Bash", "tool_input": {"command": c}, "cwd": "/"}),
            ("agy", lambda c: {"toolCall": {"name": "run_command", "args": {"CommandLine": c}}, "cwd": "/"}),
        ):
            def answer(command):
                return subprocess.run([str(ROOT / "hooks" / cli / "guard-bash")], input=json.dumps(payload(command)),
                                      capture_output=True, text=True, check=True).stdout
            self.assertEqual(answer("ls -la"), "")
            out = json.loads(answer("grim /tmp/a.png"))
            got = out if cli == "agy" else out["hookSpecificOutput"]
            self.assertEqual(got.get("decision") or got.get("permissionDecision"), "deny")
            self.assertIn("Claude Code", got.get("reason") or got.get("permissionDecisionReason"))

    def test_guard_hook_wiring_keeps_other_entries_and_waits_for_the_guardian(self):
        wire = ROOT / "scripts" / "wire-guard-hook"
        theirs = {"hooks": [{"type": "command", "command": "echo orca"}]}
        files = {"codex": (".codex/hooks.json", {"hooks": {"PreToolUse": [theirs]}}),
                 "gemini": (".gemini/config/hooks.json", {"orca-status": {"Stop": [{"command": "echo orca"}]}})}
        for cli, (name, before) in files.items():
            with tempfile.TemporaryDirectory() as tmp:
                def call(*args):
                    return subprocess.run([str(wire), *args, cli], env=dict(os.environ, HOME=tmp),
                                          capture_output=True, text=True)
                path = Path(tmp) / name
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps(before))
                self.assertEqual(call("--check").returncode, 0)
                self.assertEqual(json.loads(path.read_text()), before)   # no guardian here, no guard
                launch = Path(tmp) / ".local/lib/weft-fabric/launch"
                launch.parent.mkdir(parents=True)
                launch.write_text("")
                self.assertEqual(call("--check").returncode, 1)
                self.assertIn("changed:", call().stdout)
                self.assertEqual(call("--check").returncode, 0)
                self.assertEqual(call().stdout, "")                       # idempotent
                data = json.loads(path.read_text())
                if cli == "codex":
                    self.assertEqual(data["hooks"]["PreToolUse"][0], theirs)  # Codex trust is by position
                    self.assertEqual(len(data["hooks"]["PreToolUse"]), 2)
                    self.assertIn("/hooks", call().stderr)
                else:
                    self.assertEqual(data["orca-status"], before["orca-status"])
                path.write_text("{ broken")
                self.assertEqual(call().returncode, 2)
                self.assertEqual(path.read_text(), "{ broken")

    def test_cli_targets_instructions_source_is_valid(self):
        manifest = json.loads((ROOT / "cli-targets.json").read_text(encoding="utf-8"))
        by_name = {c["name"]: c for c in manifest["clis"]}
        self.assertEqual(by_name["dsh"].get("instructions_source"), "principles/AGENTS.local-model.md")
        self.assertIsNone(by_name["hermes"].get("instructions"))
        self.assertIsNone(by_name["hermes"].get("instructions_source"))
        self.assertTrue((ROOT / "principles" / "AGENTS.local-model.md").is_file())


if __name__ == "__main__":
    unittest.main()
