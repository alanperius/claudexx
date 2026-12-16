"""Exercise preflight failure boundaries with inert fixture processes."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import windows_native_preflight as fixture


class ForegroundPreflightTest(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.work = Path(temporary).resolve()
        self.home = self.work / "codex"
        self.home.mkdir()
        self.report = self.work / "result.txt"
        self.enterContext(patch.dict(os.environ, {"CODEX_HOME": str(self.home),
                                                 "CLAUDEXX_HOSTED_FIXTURE_ROOT": str(self.work)}))
        self.enterContext(patch.object(sys, "argv", ["preflight", str(self.report), __file__, __file__]))

    def test_preflight_cannot_authorize_existing_codex_state_for_cleanup(self):
        self.assertEqual(fixture.disposable_codex_home(self.report), self.home)
        existing = self.home / "synthetic-session"
        existing.touch()
        with self.assertRaises(ValueError):
            fixture.main()
        self.assertTrue(existing.is_file())
        self.assertFalse(self.report.exists())

    def test_existing_or_mismatched_report_is_never_opened_for_writing(self):
        self.report.write_text("synthetic original", encoding="utf-8")
        with patch.object(fixture, "preflight") as preflight:
            with self.assertRaises(FileExistsError):
                fixture.main()
            preflight.assert_not_called()
        self.assertEqual(self.report.read_text(encoding="utf-8"), "synthetic original")
        with self.assertRaises(ValueError):
            fixture.disposable_codex_home(self.work / "elsewhere.txt")

    def test_cleanup_waits_for_successful_preflight(self):
        with (patch.object(fixture, "preflight", side_effect=subprocess.TimeoutExpired("synthetic", 5)),
              patch.object(fixture.shutil, "rmtree") as remove):
            with self.assertRaises(SystemExit) as exit_status:
                fixture.main()
            self.assertEqual(exit_status.exception.code, 1)
            remove.assert_not_called()
        self.assertIn("cleanup deferred", self.report.read_text(encoding="utf-8"))
        self.report.unlink()
        with patch.object(fixture, "preflight", return_value={"foreground_app_server": True}):
            fixture.main()
        self.assertFalse(self.home.exists())
        self.assertIn('"foreground_app_server": true', self.report.read_text(encoding="utf-8"))

    def test_https_marketplaces_use_disposable_profiles_and_anonymous_git(self):
        codex, claude = Path("fixture-codex.exe"), Path("fixture-claude.exe")
        git = self.work / "Program Files" / "Git" / "cmd" / "git.exe"
        git.parent.mkdir(parents=True)
        git.touch()
        env = {"SYSTEMROOT": str(self.work / "Windows"), "PATH": str(self.work / "bin"),
               "CLAUDE_CONFIG_DIR": str(self.work / "prior-claude"), "CODEX_HOME": str(self.home),
               "ANTHROPIC_API_KEY": "synthetic-placeholder"}
        notes = []
        with patch.object(fixture, "run") as run, patch.object(fixture, "assert_package") as packages:
            verified = fixture.verify_https_marketplaces(claude, codex, self.work, self.work, env,
                                                         "fixture-version", notes.append)
        self.assertEqual(verified, {"claude": "native-https", "codex": "native-https"})
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual(len(commands), 3)
        self.assertEqual(commands[0][:5], [claude, "plugin", "install", "claudexx", "--marketplace"])
        self.assertTrue(commands[0][-1].startswith("https://github.com/alanperius/claudexx.git#"))
        self.assertEqual(commands[1][:4], [codex, "plugin", "marketplace", "add"])
        self.assertEqual(commands[2], [codex, "plugin", "add", "claudexx@claudexx-local"])
        self.assertEqual(notes[:3], ["Claude anonymous install", "Codex anonymous marketplace", "Codex candidate install"])
        self.assertEqual(notes[3:], ["Verified Claude cache bytes from anonymous HTTPS.",
                                     "Verified Codex cache bytes from anonymous HTTPS."])
        for index, call in enumerate(run.call_args_list):
            public = call.args[2]
            self.assertNotIn("ANTHROPIC_API_KEY", public)
            self.assertEqual(public["GIT_ALLOW_PROTOCOL"], "https:file" if index == 0 else "https")
            self.assertEqual(public["GIT_TERMINAL_PROMPT"], "0")
            self.assertEqual(public["GIT_CONFIG_KEY_0"], "credential.helper")
            self.assertEqual(public["GIT_CONFIG_VALUE_0"], "")
            self.assertNotEqual(public["CODEX_HOME"], env["CODEX_HOME"])
            self.assertNotEqual(public["CLAUDE_CONFIG_DIR"], env["CLAUDE_CONFIG_DIR"])
        self.assertEqual(packages.call_count, 2)

    def test_https_marketplaces_checks_codex_and_direct_git_after_claude_failure(self):
        git = self.work / "Program Files" / "Git" / "cmd" / "git.exe"
        git.parent.mkdir(parents=True)
        git.touch()
        env = {"SYSTEMROOT": str(self.work / "Windows"), "PATH": str(self.work / "bin")}
        notes = []
        failure = fixture.NativeCommandError("fixture")
        with (patch.object(fixture, "run", side_effect=[failure, failure, None, None, None, None, None]) as run,
              patch.object(fixture, "assert_package") as packages):
            verified = fixture.verify_https_marketplaces("claude", "codex", self.work, self.work, env,
                                                         "fixture", notes.append)
        self.assertEqual(verified, {"claude": "local-marketplace-from-https", "codex": "native-https"})
        self.assertEqual(run.call_args_list[1].args[0][:4], ["claude", "plugin", "marketplace", "add"])
        self.assertNotEqual(run.call_args_list[0].args[2]["CLAUDE_CONFIG_DIR"],
                            run.call_args_list[1].args[2]["CLAUDE_CONFIG_DIR"])
        self.assertEqual(run.call_args_list[2].args[0][:4], ["codex", "plugin", "marketplace", "add"])
        self.assertEqual(run.call_args_list[4].args[0][:2], [git, "clone"])
        self.assertEqual(run.call_args_list[-1].args[2]["GIT_ALLOW_PROTOCOL"], "file")
        self.assertEqual(packages.call_count, 3)
        self.assertIn("Direct anonymous HTTPS clone succeeded=True", notes)

    def test_https_cache_verification_never_accepts_line_ending_changes(self):
        source = self.work / "source"
        source.mkdir()
        member = Path("fictional.txt")
        (source / member).write_bytes(b"synthetic\n")
        (self.home / member).write_bytes(b"synthetic\r\n")
        with patch.object(fixture.package_files, "PLUGIN", [member]):
            with self.assertRaisesRegex(AssertionError, "changed=1, line_endings_only=1"):
                fixture.assert_package(self.home, source)

    def test_https_cache_verification_requires_exact_filename_case(self):
        source = self.work / "source"
        source.mkdir()
        member = Path("fictional.txt")
        (source / member).write_bytes(b"synthetic\n")
        (self.home / "Fictional.txt").write_bytes(b"synthetic\n")
        with patch.object(fixture.package_files, "PLUGIN", [member]):
            with self.assertRaisesRegex(AssertionError, "missing=1, extra=1, changed=0"):
                fixture.assert_package(self.home, source)

    def test_reinstall_verifies_archive_and_binding_after_each_operation(self):
        bridge = self.work / "bridge"
        bridge.mkdir()
        binding = bridge / "binding.json"
        binding.write_bytes(b'{"return_checkpoint":{"last_receipt":"fixture"}}')
        archive = bridge / "history.sqlite3"
        archive.write_bytes(b"stub for the fixture archive fingerprint")
        args = ("claude", "codex", self.work, self.work, {}, self.work / "claude-cache",
                self.work / "codex-cache", "fixture-digest")
        with (patch.object(fixture, "run") as run,
              patch.object(fixture, "assert_package", return_value="fixture-digest") as verify):
            fixture.verify_reinstall(*args)
            self.assertEqual([call.args[0] for call in run.call_args_list], [
                ["claude", "plugin", "uninstall", "claudexx@claudexx-marketplace", "--keep-data"],
                ["claude", "plugin", "install", "claudexx@claudexx-marketplace"],
                ["codex", "plugin", "remove", "claudexx@claudexx-local"],
                ["codex", "plugin", "add", "claudexx@claudexx-local"],
            ])
            self.assertEqual(verify.call_count, 2)

        def mutate_archive(*_):
            archive.write_bytes(b"unexpected change")

        with patch.object(fixture, "run", side_effect=mutate_archive) as run:
            with self.assertRaisesRegex(AssertionError, "changed during plugin removal"):
                fixture.verify_reinstall(*args)
            run.assert_called_once()

    def test_version_cycle_rejects_modified_catalog_before_marketplace_commands(self):
        bridge = self.work / "bridge"
        bridge.mkdir()
        (bridge / "binding.json").write_bytes(b'{"return_checkpoint":{"last_receipt":"fixture"}}')
        (bridge / "history.sqlite3").write_bytes(b"stub for the fixture archive fingerprint")
        catalog = fixture.copy_lifecycle_catalog(self.work)
        package = catalog / "plugins" / "claudexx"
        baseline = fixture.assert_package(package, package)
        fixture.set_fixture_version(package, fixture.BASELINE, fixture.CANDIDATE)
        self.assertEqual(fixture.assert_package(package, package), fixture.CANDIDATE_CACHE_DIGEST)
        fixture.set_fixture_version(package, fixture.CANDIDATE, fixture.BASELINE)
        self.assertEqual(fixture.assert_package(package, package), baseline)
        changed = package / "hooks" / "codex.json"
        changed.write_bytes(changed.read_bytes() + b"\n")
        with patch.object(fixture, "run") as run:
            with self.assertRaisesRegex(AssertionError, "differs from the qualified distribution"):
                fixture.verify_version_cycle("claude", "codex", self.work, self.work, {}, catalog,
                                             baseline, lambda _: None)
            run.assert_not_called()

    def test_disappearing_endpoint_blocks_a_stdio_fallback(self):
        home = Path.cwd() / "fake-codex-home"
        server_endpoint = home / "app-server-control" / "app-server-control.sock"
        process = MagicMock()
        process.poll.return_value = None
        with (patch.object(fixture.transport, "daemon_socket", side_effect=[server_endpoint, None]),
              patch.object(fixture.codexp, "codex_home", return_value=home),
              patch.object(fixture.subprocess, "Popen", return_value=process) as launch):
            with self.assertRaises(PermissionError):
                with fixture.foreground_app_server("fixture-codex.exe", home, {"CODEX_HOME": str(home)}, home):
                    self.fail("unexpected App Server")
        launch.assert_called_once()
        process.terminate.assert_called_once()
        process.wait.assert_called_once_with(timeout=5)

    def test_rejects_an_unrelated_peer_before_reading_threads(self):
        home = Path.cwd() / "fake-codex-home"
        process = MagicMock(pid=21)
        server = MagicMock()
        with (patch.object(fixture.transport, "daemon_socket", return_value=home / "fixture.sock"),
              patch.object(fixture.subprocess, "Popen", return_value=process),
              patch.object(fixture.codexp.AppServer, "__enter__", return_value=server),
              patch.object(fixture.codexp.AppServer, "__exit__", return_value=False),
              patch.object(fixture.transport.windows_peer, "socket_peer_id", return_value=15)):
            with self.assertRaisesRegex(AssertionError, "Unexpected foreground"):
                with fixture.foreground_app_server("fixture-codex.exe", home, {"CODEX_HOME": str(home)}, home):
                    self.fail("unexpected App Server")
        server.request.assert_not_called()

    def test_escalates_only_the_owned_child_with_bounded_waits(self):
        process = MagicMock()
        process.poll.return_value = None
        process.wait.side_effect = [subprocess.TimeoutExpired("fixture", 5), 1]
        fixture.stop_foreground(process)
        process.terminate.assert_called_once()
        process.kill.assert_called_once()
        self.assertEqual([call.kwargs for call in process.wait.call_args_list], [{"timeout": 5}, {"timeout": 5}])


if __name__ == "__main__":
    unittest.main()
