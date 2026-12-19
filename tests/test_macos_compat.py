from __future__ import annotations

import importlib.machinery
import importlib.util
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]


def _load(name: str, rel_path: str):
    path = REPO / rel_path
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


agentsync = _load("agentsync_mac_test", "scripts/agentsync")
guard_bash = _load("guard_bash_mac_test", "scripts/guard-bash-check")
wptc = _load("wptc_mac_test", "tools/wptc")
wfleet = _load("wfleet_mac_test", "tools/wfleet")
wremote = _load("wremote_mac_test", "tools/wremote")


class LaunchdTimerTests(unittest.TestCase):
    def test_render_launchd_plist_parses_as_valid_plist(self):
        wagent = Path("/Users/alice/dev/weft-fabric/tools/wagent")
        log = Path("/Users/alice/Library/Logs/weft-fabric-sync.log")
        # Whether this host has the guardian must not decide the answer.
        with tempfile.TemporaryDirectory() as tmp:
            launcher = Path(tmp) / "launch"
            with mock.patch.object(agentsync, "GUARDIAN", launcher):
                xml_text = agentsync.render_launchd_plist(wagent, log, home=Path("/Users/alice"))
                launcher.touch()
                guarded = agentsync.render_launchd_plist(wagent, log, home=Path("/Users/alice"))
        self.assertEqual(plistlib.loads(guarded.encode("utf-8"))["ProgramArguments"],
                         [str(launcher), "run", "--repo", str(agentsync.REPO), "--quiet", "--timer"])
        data = plistlib.loads(xml_text.encode("utf-8"))
        self.assertEqual(data["Label"], agentsync.LAUNCHD_LABEL)
        self.assertEqual(data["ProgramArguments"], [str(wagent), "sync", "--local", "--quiet"])
        self.assertEqual(data["StartInterval"], 3600)
        self.assertTrue(data["RunAtLoad"])
        self.assertIn("/opt/homebrew/bin", data["EnvironmentVariables"]["PATH"])
        self.assertEqual(data["StandardOutPath"], str(log))
        self.assertEqual(data["StandardErrorPath"], str(log))

    def test_install_timer_dispatches_to_launchd_on_darwin(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            calls: list[list[str]] = []

            def fake_run(cmd, **kw):
                calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, "", "")

            with mock.patch.object(sys, "platform", "darwin"), \
                 mock.patch.object(Path, "home", return_value=fake_home), \
                 mock.patch.object(agentsync.shutil, "which", return_value="/bin/launchctl"), \
                 mock.patch.object(agentsync, "run", side_effect=fake_run):
                rc = agentsync.install_timer()

            self.assertEqual(rc, 0)
            plist_path = fake_home / "Library" / "LaunchAgents" / f"{agentsync.LAUNCHD_LABEL}.plist"
            self.assertTrue(plist_path.is_file())
            parsed = plistlib.loads(plist_path.read_bytes())
            self.assertEqual(parsed["Label"], agentsync.LAUNCHD_LABEL)
            self.assertEqual(calls[0][:2], ["launchctl", "bootout"])
            self.assertEqual(calls[1][:2], ["launchctl", "bootstrap"])
            self.assertEqual(calls[1][3], str(plist_path))

    def test_install_launchd_timer_falls_back_to_load_when_bootstrap_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            calls: list[list[str]] = []

            def fake_run(cmd, **kw):
                calls.append(cmd)
                if cmd[:2] == ["launchctl", "bootstrap"]:
                    return subprocess.CompletedProcess(cmd, 125, "", "Domain does not support specified action")
                return subprocess.CompletedProcess(cmd, 0, "", "")

            with mock.patch.object(Path, "home", return_value=fake_home), \
                 mock.patch.object(agentsync.shutil, "which", return_value="/bin/launchctl"), \
                 mock.patch.object(agentsync, "run", side_effect=fake_run):
                rc = agentsync.install_launchd_timer()

            self.assertEqual(rc, 0)
            self.assertEqual([c[1] for c in calls], ["bootout", "bootstrap", "unload", "load"])


class WptcSeatbeltTests(unittest.TestCase):
    def test_render_seatbelt_profile_is_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            lib_dir = base / "lib"
            sock_dir = base / "sock"
            work_dir = base / "work"
            for d in (lib_dir, sock_dir, work_dir):
                d.mkdir()
            sb = wptc._render_seatbelt_profile(lib_dir, sock_dir, work_dir, "/usr/bin/python3")
            self.assertIn("(version 1)", sb)
            self.assertIn("(deny default)", sb)
            self.assertIn('(import "system.sb")', sb)
            self.assertIn("(allow file-map-executable", sb)
            self.assertIn(f'(subpath "{lib_dir.resolve()}")', sb)
            self.assertIn(f'(remote unix-socket (subpath "{sock_dir.resolve()}"))', sb)
            # Must not grant broad network or user home access.
            self.assertNotIn("(allow network*)", sb)
            self.assertNotIn(str(Path.home()), sb)

    def test_build_seatbelt_cmd_writes_profile_and_clean_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            lib_dir = base / "lib"
            sock_dir = base / "sock"
            work_dir = base / "work"
            for d in (lib_dir, sock_dir, work_dir):
                d.mkdir()
            profile = base / "ptc.sb"
            with mock.patch.object(wptc.shutil, "which", return_value="/usr/bin/sandbox-exec"):
                cmd, env = wptc._build_seatbelt_cmd(lib_dir, sock_dir, work_dir, profile)
            self.assertTrue(profile.is_file())
            self.assertEqual(cmd[:3], ["/usr/bin/sandbox-exec", "-f", str(profile.resolve())])
            self.assertEqual(env["HOME"], str(work_dir.resolve()))
            self.assertEqual(env["TMPDIR"], str(work_dir.resolve()))
            self.assertEqual(env["PTC_SOCK"], str(sock_dir.resolve() / "broker.sock"))

    def test_run_ptc_script_uses_seatbelt_on_darwin(self):
        captured: dict = {}

        def fake_run(cmd, **kw):
            captured["cmd"] = cmd
            captured["env"] = kw.get("env")
            captured["cwd"] = kw.get("cwd")
            return subprocess.CompletedProcess(cmd, 0, "hello\n", "")

        with mock.patch.object(sys, "platform", "darwin"), \
             mock.patch.object(wptc, "discover_servers", return_value={}), \
             mock.patch.object(wptc, "_record_metric"), \
             mock.patch.object(wptc.shutil, "which", return_value="/usr/bin/sandbox-exec"), \
             mock.patch.object(wptc.subprocess, "run", side_effect=fake_run):
            res = wptc.run_ptc_script("print('hello')")

        self.assertTrue(res["ok"])
        self.assertEqual(res["stats"]["sandbox"], "seatbelt")
        self.assertEqual(captured["cmd"][0], "/usr/bin/sandbox-exec")
        self.assertEqual(captured["cwd"], captured["env"]["HOME"])


class GuardBashMacOSTests(unittest.TestCase):
    def test_screencapture_triggers_ask(self):
        res = guard_bash.evaluate("screencapture -x /tmp/desktop.png", "/tmp")
        self.assertEqual(res.get("decision"), "ask")

    def test_ffmpeg_avfoundation_triggers_ask(self):
        res = guard_bash.evaluate("ffmpeg -f avfoundation -i 1 /tmp/out.mp4", "/tmp")
        self.assertEqual(res.get("decision"), "ask")


class FleetMacOSProbeTests(unittest.TestCase):
    def test_wfleet_probe_checks_launchctl_on_darwin(self):
        self.assertIn("launchctl print", wfleet.PROBE)
        self.assertIn("me.unattached.weft-fabric-sync", wfleet.PROBE)

    def test_wremote_path_includes_homebrew_and_tailscale_app(self):
        self.assertIn("/opt/homebrew/bin", wremote.PATH_PREFIX)
        self.assertIn("/Applications/Tailscale.app/Contents/MacOS", wremote.PATH_PREFIX)


class UpdateallMacOSTests(unittest.TestCase):
    def test_updateall_syntax_and_bash32_safe_ask(self):
        script = REPO / "tools" / "updateall"
        text = script.read_text(encoding="utf-8")
        res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        # Bash 3.2 on macOS fails on ${var,,}; ask() must stay portable.
        self.assertNotIn("${ans,,}", text)
        self.assertIn("brew outdated --cask --greedy", text)
        self.assertIn("softwareupdate -l", text)
        self.assertIn("uv tool upgrade --all", text)
        # On Darwin, brew runs before npm/pipx/uv.
        self.assertLess(text.index('if [ "$DARWIN" = 1 ] && have brew; then'), text.index("# ---------- npm globals"))


if __name__ == "__main__":
    unittest.main()
