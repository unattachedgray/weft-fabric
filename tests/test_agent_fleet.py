from __future__ import annotations

import argparse
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]


def load_script(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class ManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agentsync = load_script("agentsync_under_test", ROOT / "scripts" / "agentsync")

    def test_current_manifest_is_valid(self):
        raw = json.loads((ROOT / "cli-targets.json").read_text())
        clis = self.agentsync.validate_manifest(raw)
        self.assertEqual([c["name"] for c in clis], ["claude", "codex", "gemini", "cursor", "dsh", "pi", "hermes"])

    def test_invalid_instructions_source_is_rejected(self):
        for bad in ("/etc/passwd", "../outside.md", "principles/does-not-exist.md", ""):
            cli = {
                "name": "dsh",
                "detect": ["true"],
                "instructions": "/tmp/x",
                "instructions_source": bad,
                "method": "symlink",
            }
            with self.assertRaises(ValueError):
                self.agentsync.validate_manifest({"clis": [cli]})

    def test_release_metadata_is_valid_and_compatible(self):
        release = self.agentsync.validate_release(json.loads((ROOT / "fabric-release.json").read_text()))
        self.assertRegex(release["version"], r"^\d+\.\d+\.\d+$")
        self.assertLessEqual(release["minimum_fabric_protocol"], release["fabric_protocol"])

    def test_duplicate_cli_is_rejected_before_reconciliation(self):
        cli = {"name": "codex", "detect": ["true"], "instructions": "/tmp/x", "method": "symlink"}
        with self.assertRaisesRegex(ValueError, "duplicate CLI"):
            self.agentsync.validate_manifest({"clis": [cli, dict(cli)]})

    def test_opaque_post_command_is_rejected(self):
        cli = {"name": "cursor", "detect": ["true"], "post": ["write something"]}
        with self.assertRaisesRegex(ValueError, "require name, check, and apply"):
            self.agentsync.validate_manifest({"clis": [cli]})

    def test_compatibility_alias_is_relinked_to_canonical_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            canonical = root / "weft-fabric" / "item"
            canonical.parent.mkdir()
            canonical.write_text("shared")
            old_root = root / "claude-skills"
            old_root.symlink_to(canonical.parent)
            installed = root / "installed"
            installed.symlink_to(old_root / "item")
            self.agentsync.changed.clear()
            self.agentsync.link(canonical, installed, False)
            self.assertEqual(installed.readlink(), canonical)

    def test_plugin_skill_eligibility_is_manifest_driven(self):
        codex = {path.name for path in self.agentsync.plugin_skills_for("codex")}
        claude = {path.name for path in self.agentsync.plugin_skills_for("claude")}
        dsh = {path.name for path in self.agentsync.plugin_skills_for("dsh")}
        self.assertIn("security-review", codex)
        self.assertNotIn("security-review", claude)
        self.assertIn("security-review", dsh)
        self.assertIn("ste", claude)
        self.assertNotIn("ste", codex)

    def test_claude_gets_plugin_skills_by_symlink_like_every_other_cli(self):
        raw = json.loads((ROOT / "cli-targets.json").read_text())
        claude = next(c for c in self.agentsync.validate_manifest(raw) if c["name"] == "claude")
        self.assertTrue(claude.get("plugin_skills"))
        self.assertTrue(claude.get("marketplace"))

    def test_hook_plugins_ride_the_marketplace_not_the_symlinks(self):
        hooked = self.agentsync.hook_plugins()
        self.assertIn("skill-detectors", hooked)
        claude = {"name": "claude", "plugin_skills": True, "marketplace": True}
        linked = {p.name for p in self.agentsync.linkable_plugin_skills(claude)}
        self.assertIn("sudo-run", linked)
        self.assertIn("ste", linked)
        self.assertNotIn("skill-detectors", linked)
        codex = {"name": "codex", "plugin_skills": True}
        self.assertIn("sudo-run", {p.name for p in self.agentsync.linkable_plugin_skills(codex)})

    def test_prune_removes_only_repo_links_that_lost_eligibility(self):
        a = self.agentsync
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            keep = d / "sudo-run"; keep.symlink_to(ROOT / "plugins/devops/skills/sudo-run")
            gone = d / "skill-detectors"; gone.symlink_to(ROOT / "plugins/skill-detectors/skills/skill-detectors")
            dangling = d / "old-skill"; dangling.symlink_to(ROOT / "plugins/nope/skills/old-skill")
            foreign = d / "mine"; foreign.symlink_to(Path(tmp))
            a.changed.clear()
            a.prune_repo_links(d, {"sudo-run"}, "codex", dry=False)
            self.assertTrue(keep.is_symlink())
            self.assertFalse(gone.exists() or gone.is_symlink())
            self.assertFalse(dangling.is_symlink())
            self.assertTrue(foreign.is_symlink())
            self.assertEqual(len(a.changed), 2)
        a.changed.clear()

    def test_skill_detectors_is_claude_only(self):
        for cli in ("codex", "gemini", "dsh", "cursor"):
            self.assertNotIn("skill-detectors", {p.name for p in self.agentsync.plugin_skills_for(cli)})

    def test_market_reconcile_keeps_hooks_and_drops_copies(self):
        a = self.agentsync
        a.changed.clear(); a.problems.clear()
        with mock.patch.object(a, "installed_market_plugins", return_value={"devops", "skill-detectors", "not-ours"}):
            a.reconcile_market_plugins(dry=True)
        self.assertIn("WOULD uninstall plugin devops@unatt (its skills are symlinked)", a.changed)
        self.assertFalse(any("skill-detectors" in c for c in a.changed))
        self.assertFalse(any("not-ours" in c for c in a.changed))
        a.changed.clear()
        with mock.patch.object(a, "installed_market_plugins", return_value=set()):
            a.reconcile_market_plugins(dry=True)
        self.assertIn("WOULD install plugin skill-detectors@unatt (ships hooks)", a.changed)
        a.changed.clear()


class ProtocolTests(unittest.TestCase):
    def test_check_json_is_live_and_machine_readable(self):
        run = subprocess.run(
            [str(ROOT / "scripts" / "agentsync"), "--check", "--json"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertIn(run.returncode, (0, 2), run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["protocol"], 1)
        self.assertIn(report["state"], ("ok", "drifted"))
        # Which CLIs are installed is a fact about the machine, not the code:
        # asserting "codex" passed on the owner host and failed on every leaf
        # without it (measured on a WSL leaf, claude only). Assert the portable
        # contract instead — something was detected and all of it is registered.
        known = {cli["name"] for cli in
                 json.loads((ROOT / "cli-targets.json").read_text())["clis"]}
        self.assertTrue(report["detected_clis"])
        self.assertLessEqual(set(report["detected_clis"]), known)
        self.assertTrue(report["repo_fingerprint"])
        release = json.loads((ROOT / "fabric-release.json").read_text())
        self.assertEqual(report["fabric_version"], release["version"])
        self.assertGreaterEqual(report["fabric_protocol"], 1)

    def test_check_sensor_fires_on_real_missing_wiring(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, HOME=tmp)
            run = subprocess.run(
                [str(ROOT / "scripts" / "agentsync"), "--check", "--json"],
                env=env, capture_output=True, text=True, timeout=30,
            )
        self.assertEqual(run.returncode, 2, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["state"], "drifted")
        self.assertTrue(report["changes"], "sensor returned drift without observable evidence")

    def test_wagent_is_the_single_front_door(self):
        run = subprocess.run([str(ROOT / "tools" / "wagent"), "doctor", "--json"],
                             capture_output=True, text=True, timeout=30)
        self.assertIn(run.returncode, (0, 2), run.stderr)
        self.assertEqual(json.loads(run.stdout)["protocol"], 1)

    def test_wagent_version_reports_version_protocol_and_build(self):
        run = subprocess.run([str(ROOT / "tools" / "wagent"), "version", "--json"],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        release = json.loads((ROOT / "fabric-release.json").read_text())
        self.assertEqual(report["version"], release["version"])
        self.assertTrue(report["build"])

    def test_setup_inspection_uses_live_sensor_without_writes(self):
        run = subprocess.run([str(ROOT / "tools" / "wsetup"), "--inspect"],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("Detected", run.stdout)
        self.assertIn("Agent CLIs:", run.stdout)
        self.assertIn("Inspection only; nothing changed.", run.stdout)

    def test_setup_refuses_an_implicit_yes_without_a_terminal(self):
        run = subprocess.run([str(ROOT / "tools" / "wsetup"), "--no-timer"],
                             input="", capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 2)
        self.assertIn("confirmation requires a terminal", run.stderr)

    def test_preclone_install_inspection_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "fabric"
            env = dict(os.environ, REPO_DIR=str(target))
            run = subprocess.run([str(ROOT / "install.sh"), "--inspect"], env=env,
                                 capture_output=True, text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("inspection only; nothing changed", run.stdout)
            self.assertFalse(target.exists())


class SecretProvisioningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wsecret = load_script("wsecret_under_test", ROOT / "tools" / "wsecret")

    def test_remote_provisioner_merges_atomically_and_reports_no_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, HOME=tmp)
            payload = {"replace": False, "credentials": {
                "OPENAI_API_KEY": {"scope": "llm", "value": "super-secret-value"},
            }}
            run = subprocess.run(
                ["python3", "-c", self.wsecret.REMOTE_PROVISIONER], input=json.dumps(payload),
                env=env, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report["names"], ["OPENAI_API_KEY"])
            self.assertNotIn("super-secret-value", run.stdout + run.stderr)
            secret_file = Path(tmp) / ".config/weft/secrets/llm.env"
            self.assertEqual(secret_file.stat().st_mode & 0o777, 0o600)
            self.assertEqual(secret_file.read_text(), "OPENAI_API_KEY=super-secret-value\n")

            # Re-provisioning an identical value converges silently: enrollment is
            # re-runnable, so this path is exercised on every repeat `wmachine enroll`.
            repeat = subprocess.run(
                ["python3", "-c", self.wsecret.REMOTE_PROVISIONER], input=json.dumps(payload),
                env=env, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(repeat.returncode, 0, repeat.stderr)
            repeat_report = json.loads(repeat.stdout)
            self.assertTrue(repeat_report["ok"])
            self.assertEqual(repeat_report["unchanged"], ["OPENAI_API_KEY"])
            self.assertNotIn("super-secret-value", repeat.stdout + repeat.stderr)
            self.assertEqual(secret_file.read_text(), "OPENAI_API_KEY=super-secret-value\n")

            # A DIFFERENT value for a name the target already holds is still refused:
            # silent overwrite is the failure mode worth keeping a guard against.
            changed = dict(payload, credentials={
                "OPENAI_API_KEY": {"scope": "llm", "value": "a-different-value"},
            })
            conflict = subprocess.run(
                ["python3", "-c", self.wsecret.REMOTE_PROVISIONER], input=json.dumps(changed),
                env=env, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(conflict.returncode, 3)
            self.assertEqual(json.loads(conflict.stdout)["conflicts"], ["OPENAI_API_KEY"])
            self.assertEqual(secret_file.read_text(), "OPENAI_API_KEY=super-secret-value\n")

    def test_transport_keeps_values_out_of_ssh_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "secrets"
            root.mkdir(parents=True)
            (root / "llm.env").write_text("OPENAI_API_KEY=never-in-argv\n")
            (root / "manifest.json").write_text(json.dumps({"OPENAI_API_KEY": {"scope": "llm"}}))
            response = subprocess.CompletedProcess(
                [], 0, json.dumps({"ok": True, "names": ["OPENAI_API_KEY"],
                                   "modes": {"llm.env": "0o600", "manifest.json": "0o600"}}), "",
            )
            args = argparse.Namespace(host="laptop", keys="OPENAI_API_KEY", all=False, replace=False)
            with mock.patch.object(self.wsecret, "ROOT", root), mock.patch.object(
                self.wsecret.subprocess, "run", return_value=response,
            ) as run:
                self.assertEqual(self.wsecret.cmd_provision(args), 0)
            command = run.call_args.args[0]
            self.assertNotIn("never-in-argv", " ".join(command))
            self.assertIn("never-in-argv", run.call_args.kwargs["input"])


class FleetRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wfleet = load_script("wfleet_under_test", ROOT / "tools" / "wfleet")
        cls.wmachine = load_script("wmachine_under_test", ROOT / "tools" / "wmachine")

    def test_fleet_registry_overrides_legacy_without_losing_legacy_hosts(self):
        with tempfile.TemporaryDirectory() as tmp:
            fleet = Path(tmp) / "fleet.json"
            legacy = Path(tmp) / "vault.json"
            fleet.write_text(json.dumps({"version": 1, "machines": {"plain": {"host": "plain-host"}}}))
            legacy.write_text(json.dumps({"vaulted": {"host": "vault-host"}, "plain": {"host": "old"}}))
            with mock.patch.object(self.wfleet, "REGISTRY", fleet), mock.patch.object(self.wfleet, "LEGACY_REGISTRY", legacy):
                self.assertEqual(self.wfleet.registry(), {"vaulted": "vault-host", "plain": "plain-host"})

    def test_an_offline_leaf_is_not_a_fleet_fault(self):
        # The fleet must work with any leaf switched off (owner rule, 2026-11-07).
        rows = {"up": {"err": ""}, "off": {"err": "unreachable"}, "slow": {"err": "timeout"}}
        def probe(name, host):
            out = {"name": name, "host": host, "fingerprint": "abc1234", "version": "v", "fabric_protocol": 9,
                   "timer": "active", "clis": [], "state": "ok", "err": rows[name]["err"]}
            return out
        release = {"version": "v", "minimum_fabric_protocol": 1}
        with mock.patch.object(self.wfleet, "registry", return_value={n: n for n in rows}), \
             mock.patch.object(self.wfleet, "probe", side_effect=probe), \
             mock.patch.object(self.wfleet, "local_head", return_value="abc1234"), \
             mock.patch.object(Path, "read_text", return_value=json.dumps(release)), \
             mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(self.wfleet.cmd_status(False), 0)
        self.assertIn("offline=2", out.getvalue())

    def test_no_vault_machine_is_recorded_atomically(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "fleet.json"
            with mock.patch.object(self.wmachine, "FLEET", target):
                self.wmachine.register_machine("laptop", "lap", False)
            data = json.loads(target.read_text())
            self.assertEqual(data["machines"]["laptop"], {"host": "lap", "vault": "not-requested"})
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)

    def test_enrollment_journal_retains_bounded_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            journals = Path(tmp) / "journals"
            with mock.patch.object(self.wmachine, "JOURNALS", journals):
                self.wmachine.record_enrollment("laptop", "lap", "start", "running")
                self.wmachine.record_enrollment("laptop", "lap", "verified", "complete")
            data = json.loads((journals / "laptop.json").read_text())
            self.assertEqual(data["last_step"], "verified")
            self.assertEqual(data["state"], "complete")
            self.assertEqual([row["step"] for row in data["history"]], ["start", "verified"])
            with mock.patch.object(self.wmachine, "JOURNALS", journals):
                self.assertEqual(self.wmachine.previous_enrollment("laptop")["last_step"], "verified")

    def test_machine_name_cannot_escape_journal_directory(self):
        with mock.patch.object(self.wmachine, "check_host", return_value=True):
            self.assertEqual(self.wmachine.cmd_enroll("safe-host", "../../escape", False, False, 30), 2)



class MarketplaceGuardTests(unittest.TestCase):
    """The hourly sync must never spawn `claude` while its access token is
    expired (that wipes the login) and must not spawn it at all when there is
    nothing to refresh."""

    @classmethod
    def setUpClass(cls):
        cls.agentsync = load_script("agentsync_market_under_test", ROOT / "scripts" / "agentsync")

    def setUp(self):
        self.agentsync.notes.clear()
        self.agentsync.changed.clear()
        self.agentsync.problems.clear()

    def _creds(self, root: Path, expires_ms):
        path = root / ".credentials.json"
        path.write_text(json.dumps({"claudeAiOauth": {"accessToken": "x", "refreshToken": "y", "expiresAt": expires_ms}}))
        return path

    def test_expired_token_is_detected_and_valid_token_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            now = 1_800_000_000_000
            self.assertTrue(self.agentsync.claude_token_expired(self._creds(root, now - 1), now_ms=now))
            self.assertTrue(self.agentsync.claude_token_expired(self._creds(root, now), now_ms=now))
            self.assertFalse(self.agentsync.claude_token_expired(self._creds(root, now + 3_600_000), now_ms=now))

    def test_missing_or_malformed_credentials_are_not_treated_as_expired(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertFalse(self.agentsync.claude_token_expired(root / "absent.json", now_ms=1))
            (root / "junk.json").write_text("{not json")
            self.assertFalse(self.agentsync.claude_token_expired(root / "junk.json", now_ms=1))
            (root / "empty.json").write_text("{}")
            self.assertFalse(self.agentsync.claude_token_expired(root / "empty.json", now_ms=1))
            (root / "list.json").write_text("[]")
            self.assertFalse(self.agentsync.claude_token_expired(root / "list.json", now_ms=1))

    def test_market_registered_reads_claude_registry_without_spawning(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertFalse(self.agentsync.market_registered(root / "absent.json"))
            reg = root / "known_marketplaces.json"
            reg.write_text(json.dumps({"claude-plugins-official": {}}))
            self.assertFalse(self.agentsync.market_registered(reg))
            reg.write_text(json.dumps({"claude-plugins-official": {}, "unatt": {"source": {}}}))
            self.assertTrue(self.agentsync.market_registered(reg))

    def test_refresh_never_spawns_claude_while_token_expired(self):
        a = self.agentsync
        with mock.patch.object(a.shutil, "which", return_value="/usr/bin/claude"), \
             mock.patch.object(a, "market_registered", return_value=False), \
             mock.patch.object(a, "repo_fingerprint", return_value="abc"), \
             mock.patch.object(a, "hook_plugins", return_value={"skill-detectors"}), \
             mock.patch.object(a, "installed_market_plugins", return_value=set()), \
             mock.patch.object(a, "claude_token_expired", return_value=True), \
             mock.patch.object(a, "run") as run:
            a.refresh_marketplace(False, True)
            run.assert_not_called()
        self.assertTrue(any("deferred" in n for n in a.notes), a.notes)
        self.assertEqual(a.changed, [])

    def test_refresh_spawns_nothing_when_repo_unmoved_and_plugins_settled(self):
        a = self.agentsync
        with mock.patch.object(a.shutil, "which", return_value="/usr/bin/claude"), \
             mock.patch.object(a, "market_registered", return_value=True), \
             mock.patch.object(a, "repo_fingerprint", return_value="abc"), \
             mock.patch.object(a, "market_stamp", return_value="abc"), \
             mock.patch.object(a, "hook_plugins", return_value={"skill-detectors"}), \
             mock.patch.object(a, "installed_market_plugins", return_value={"skill-detectors"}), \
             mock.patch.object(a, "claude_token_expired", return_value=False), \
             mock.patch.object(a, "run") as run:
            a.refresh_marketplace(False, True)
            run.assert_not_called()
        self.assertEqual(a.notes, [])

    def test_refresh_runs_once_per_repo_move_and_stamps_it(self):
        a = self.agentsync
        with tempfile.TemporaryDirectory() as tmp:
            stamp = Path(tmp) / "state" / "marketplace-refreshed"
            ok = subprocess.CompletedProcess(["claude"], 0, "", "")
            with mock.patch.object(a, "MARKET_STAMP", stamp), \
                 mock.patch.object(a.shutil, "which", return_value="/usr/bin/claude"), \
                 mock.patch.object(a, "market_registered", return_value=True), \
                 mock.patch.object(a, "repo_fingerprint", return_value="def"), \
                 mock.patch.object(a, "hook_plugins", return_value=set()), \
                 mock.patch.object(a, "installed_market_plugins", return_value=set()), \
                 mock.patch.object(a, "claude_token_expired", return_value=False), \
                 mock.patch.object(a, "run", return_value=ok) as run:
                a.refresh_marketplace(False, True)
                run.assert_called_once_with(["claude", "plugin", "marketplace", "update", "unatt"])
                self.assertEqual(stamp.read_text().strip(), "def")
                run.reset_mock()
                a.refresh_marketplace(False, True)   # same HEAD: nothing to do
                run.assert_not_called()

    def test_failed_refresh_leaves_no_stamp(self):
        a = self.agentsync
        with tempfile.TemporaryDirectory() as tmp:
            stamp = Path(tmp) / "marketplace-refreshed"
            bad = subprocess.CompletedProcess(["claude"], 1, "", "boom")
            with mock.patch.object(a, "MARKET_STAMP", stamp), \
                 mock.patch.object(a.shutil, "which", return_value="/usr/bin/claude"), \
                 mock.patch.object(a, "market_registered", return_value=True), \
                 mock.patch.object(a, "repo_fingerprint", return_value="def"), \
                 mock.patch.object(a, "hook_plugins", return_value=set()), \
                 mock.patch.object(a, "installed_market_plugins", return_value=set()), \
                 mock.patch.object(a, "claude_token_expired", return_value=False), \
                 mock.patch.object(a, "run", return_value=bad):
                a.refresh_marketplace(False, True)
            self.assertFalse(stamp.exists())
            self.assertTrue(any("could not refresh" in n for n in a.notes), a.notes)


class HomeAgentsExclusionTests(unittest.TestCase):
    SCRIPT = ROOT / "scripts" / "claude-exclude-home-agents"

    def run_script(self, home: Path, *args: str) -> subprocess.CompletedProcess:
        env = dict(os.environ, HOME=str(home))
        return subprocess.run([str(self.SCRIPT), *args], env=env, capture_output=True, text=True)

    def test_shared_symlink_is_excluded_once_and_other_settings_survive(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "AGENTS.md").symlink_to(ROOT / "principles" / "AGENTS.md")
            settings = home / ".claude" / "settings.json"
            settings.parent.mkdir()
            settings.write_text(json.dumps({"theme": "dark", "claudeMdExcludes": ["/x/CLAUDE.md"]}))
            self.assertEqual(self.run_script(home, "--check").returncode, 1)
            self.assertIn("changed:", self.run_script(home).stdout)
            self.assertEqual(self.run_script(home, "--check").returncode, 0)
            self.assertEqual(self.run_script(home).stdout, "")   # idempotent
            data = json.loads(settings.read_text())
            self.assertEqual(data["theme"], "dark")
            self.assertEqual(data["claudeMdExcludes"], ["/x/CLAUDE.md", str(home / "AGENTS.md")])

    def test_own_home_agents_file_is_never_hidden(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "AGENTS.md").write_text("my own notes")
            settings = home / ".claude" / "settings.json"
            settings.parent.mkdir()
            settings.write_text(json.dumps({"claudeMdExcludes": [str(home / "AGENTS.md")]}))
            self.assertEqual(self.run_script(home, "--check").returncode, 1)
            self.run_script(home)
            self.assertNotIn("claudeMdExcludes", json.loads(settings.read_text()))

    def test_unreadable_settings_are_refused_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "AGENTS.md").symlink_to(ROOT / "principles" / "AGENTS.md")
            settings = home / ".claude" / "settings.json"
            settings.parent.mkdir()
            settings.write_text("{not json")
            self.assertEqual(self.run_script(home).returncode, 2)
            self.assertEqual(settings.read_text(), "{not json")

    def test_legacy_alias_import_is_dropped(self):
        a = load_script("agentsync_alias_test", ROOT / "scripts" / "agentsync")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "CLAUDE.md"
            machine = Path(tmp) / "MACHINE.md"
            legacy = a.REPO.parent / "claude-skills" / "principles" / "AGENTS.md"
            path.write_text(f"@{a.CANON}\n@{machine}\n\n@{legacy}\n\n# notes\n")
            a.changed.clear()
            a.ensure_imports(path, [a.CANON, machine], False)
            self.assertEqual(path.read_text(), f"@{a.CANON}\n@{machine}\n\n# notes\n")
            a.changed.clear()
            a.ensure_imports(path, [a.CANON, machine], False)
            self.assertEqual(a.changed, [])

    def test_checkout_named_like_the_alias_still_converges(self):
        a = load_script("agentsync_old_name_test", ROOT / "scripts" / "agentsync")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "claude-skills"
            canon = repo / "principles" / "AGENTS.md"
            path = Path(tmp) / "CLAUDE.md"
            path.write_text(f"@{canon}\n\n# notes\n")
            with mock.patch.object(a, "REPO", repo):
                a.changed.clear()
                a.ensure_imports(path, [canon], False)
            self.assertEqual(a.changed, [])
            self.assertEqual(path.read_text(), f"@{canon}\n\n# notes\n")


if __name__ == "__main__":
    unittest.main()
