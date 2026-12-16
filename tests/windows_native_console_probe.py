"""Verify that ConPTY drafts cannot accidentally submit a history line or modal."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import windows_native_console as fixture
from windows_backend_trace import parse_sites
from windows_native_roundtrip import (HOOK_STDERR, STDERR_REDIRECT, describe_claude_timeout, describe_failed_push,
                                     describe_rollout_boundary, diagnostic_marketplace, fixture_hook_command,
                                     probe_incremental_backend, report_hook_failure, report_stderr)


class DraftProbe(unittest.TestCase):
    def terminal(self, *chunks):
        console = self.enterContext(patch.object(fixture, "PseudoTerminal")).return_value
        console.read.side_effect = (*chunks, b"", b"")
        return fixture.WindowsTerminal([], None, {}), console

    def test_requires_fresh_full_composer_and_uses_vt_rendering(self):
        statement = "fictional draft"
        terminal, console = self.terminal(
            "› Ask Codex to do anything\x1b[1;1H".encode(),
            "\x1b[2K› fictional \x1b[34m".encode(), b"draft\x1b[0m",
        )
        terminal.prompt(statement)
        self.assertEqual([call.args[0] for call in console.send.call_args_list], [statement.encode(), b"\r"])

    def test_history_and_modal_do_not_authorize_enter(self):
        command = "$to-claude"
        for stale in (f"Previous command: {command}\n› ", f"Confirm {command}?\n› No, exit"):
            with self.subTest(stale=stale):
                terminal, console = self.terminal(stale.encode(), b"")
                with patch.object(fixture.time, "monotonic", side_effect=[0, 0, 17]):
                    with self.assertRaises(fixture.DraftNotDisplayed):
                        terminal.prompt(command)
                console.send.assert_called_once_with(command.encode())

    def test_modal_after_a_verified_draft_still_blocks_enter(self):
        command = "$to-claude"
        for modal in (
            b"\x1b[2J\x1b[HNo, exit",
            b"\x1b[2;1HThis conversation is open in another app\x1b[1;20H",
        ):
            with self.subTest(modal=modal):
                terminal, console = self.terminal(b"", f"› {command}".encode(), modal)
                with self.assertRaises(fixture.DraftNotDisplayed):
                    terminal.prompt(command)
                console.send.assert_called_once_with(command.encode())

    def test_cursor_before_the_end_of_an_indented_draft_does_not_authorize_enter(self):
        command = "$to-claude"
        terminal, console = self.terminal(b"", f"    › {command}\x1b[1;13H".encode())
        with patch.object(fixture.time, "monotonic", side_effect=[0, 0, 17]):
            with self.assertRaises(fixture.DraftNotDisplayed):
                terminal.prompt(command)
        console.send.assert_called_once_with(command.encode())

    def test_return_command_can_span_control_sequences(self):
        terminal, _ = self.terminal(b"", b"claude --resume \x1b[34m", b"fixture-session\x1b[0m")
        terminal.wait_return(b"claude --resume fixture-session", terminal.return_view())
        self.assertNotIn(b"claude --resume fixture-session", terminal.output)

    def test_redraw_does_not_make_an_existing_return_command_fresh(self):
        command = b"claude --resume fixture-session"
        line = b"Previous: " + command
        for update in (b"\x1b]0;Spinner\a", b"\r" + line):
            with self.subTest(update=update):
                terminal, _ = self.terminal(line, update)
                baseline = terminal.return_view()
                with patch.object(fixture.time, "monotonic", side_effect=[0, 0, 17]):
                    with self.assertRaises(fixture.ReturnCommandNotDisplayed):
                        terminal.wait_return(command, baseline)

    def test_return_receipt_can_be_visible_when_raw_bytes_are_fragmented(self):
        for line in (b"Codexp \x1b[34mreturn receipt", b"Codexp return\x1b[2;1Hreceipt"):
            with self.subTest(line=line):
                terminal, _ = self.terminal(line)
                terminal.drain()
                self.assertNotIn(b"Codexp return receipt", terminal.output)
                self.assertTrue(terminal.shows_return_receipt(after=0))


class ClaudeDraftProbe(unittest.TestCase):
    def test_rollout_diagnostic_distinguishes_the_extended_path_without_reporting_it(self):
        thread = "synthetic-thread"
        with tempfile.TemporaryDirectory() as work:
            home = Path(work).resolve()
            rollout = "\\\\?\\" + str(home / "synthetic-rollout.jsonl")
            server = MagicMock()
            server.request.return_value = {"thread": {"id": thread, "path": rollout, "ephemeral": False}}
            logs = []
            describe_rollout_boundary(server, thread, home, logs.append)
            server.request.assert_called_once_with("thread/read", {"threadId": thread}, timeout=5)
        self.assertIn("has_path=True, extended=True", logs[0])
        self.assertIn("comparison_without_prefix=True", logs[0])
        self.assertNotIn(str(home), logs[0])

    def test_direct_backend_diagnostic_does_not_log_untrusted_result_or_stderr(self):
        private = "synthetic output not for logging"
        launcher, workspace, source = map(Path, ("cache/codexp.py", "workspace", "isolated-profile/fixture.jsonl"))
        for status, result, category, error in (
            (0, {"transfer": "incremental"}, "incremental", "none"),
            (0, {"transfer": private}, "unverified", "none"),
            (1, {"error": "Codex reports an active writer. " + private}, "unverified", "active-writer"),
            (1, {"error": private}, "unverified", "unclassified"),
        ):
            with self.subTest(status=status, category=category):
                logs = []
                stdout = b'{"progress":"fictional"}\n' + json.dumps(result).encode()
                with patch("windows_native_roundtrip.run_launcher_probe",
                           return_value=(status, stdout, private.encode())) as probe:
                    probe_incremental_backend(launcher, {}, workspace, source, "synthetic-session", ([], []), logs.append)
                    command, working_directory, _, event = probe.call_args.args
                    self.assertEqual(Path(command[-2]).name, "windows_backend_trace.py")
                    self.assertEqual(command[-1], str(launcher))
                    self.assertEqual(working_directory, workspace)
                    self.assertEqual(json.loads(event), {"session_id": "synthetic-session", "transcript_path": str(source),
                                                        "command_args": "--no-copy"})
                self.assertEqual(logs[0], f"Direct Claude backend after TUI timeout: exit={status}, transfer={category}, "
                                          f"error={error}, new_loopback_requests=False")
                self.assertEqual(logs[1:], ["Observed backend exception sites: none"] if status else [])

    def test_trace_records_locations_and_never_emits_exception_arguments(self):
        private = "synthetic path should stay private"
        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve()
            package = root / "codexp_cli"
            package.mkdir()
            (package / "history.py").write_text(f"def step():\n    raise PermissionError({private!r})\n", encoding="utf-8")
            (package / "delivery.py").write_text("from .history import step\n\ndef transfer():\n    step()\n", encoding="utf-8")
            scripts = root / "bin"
            scripts.mkdir()
            launcher = scripts / "codexp.py"
            launcher.write_text(
                "import sys\nfrom pathlib import Path\n"
                "sys.path.insert(0, str(Path(__file__).resolve().parents[1]))\n"
                "from codexp_cli.delivery import transfer\ntry:\n    transfer()\nexcept PermissionError:\n    sys.exit(1)\n",
                encoding="utf-8")
            test_trace = Path(__file__).with_name("windows_backend_trace.py")
            result = subprocess.run([sys.executable, "-I", "-B", str(test_trace), str(launcher)],
                                    capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(parse_sites(result.stderr), ["history:2:PermissionError"])
        self.assertNotIn(private.encode(), result.stderr)

    def test_timeout_diagnoses_incremental_draft_without_dumping_the_screen(self):
        terminal = object.__new__(fixture.WindowsClaude)
        terminal.checking_incremental_draft = True
        prefix = "/to-codex --no"
        private = " fictional hint not printed"
        terminal.return_view = MagicMock(return_value=f"❯ {prefix}{private}\nauto mode on")
        result = []
        describe_claude_timeout(terminal, fixture.ClaudeScreenTimeout("visible draft"),
                                MagicMock(captured=[None] * 3), result.append)
        self.assertIn(f"composer_length={len(prefix + private)}, matching_prefix={len(prefix)}", result[1])
        self.assertIn("command_visible=False, blocked=False", result[1])
        self.assertNotIn(private, "\n".join(result))

    def test_initial_forward_retains_the_original_terminal_contract(self):
        terminal = object.__new__(fixture.WindowsClaude)
        command = "/to-codex --claude-alias claude"
        with patch.object(fixture.ClaudeConsole, "submit") as initial:
            terminal.submit(command)
        initial.assert_called_once_with(command)

    def test_idle_uses_the_last_composer_and_rejects_an_active_turn(self):
        screen = "❯ previous prompt\nfictional answer\n❯\nauto mode on"
        self.assertTrue(fixture.WindowsClaude.idle(screen))
        self.assertFalse(fixture.WindowsClaude.idle(screen + "\nesc to interrupt"))
        self.assertFalse(fixture.WindowsClaude.idle(screen + "\n❯ unsent input"))

    def test_history_a_late_dialog_and_an_active_turn_do_not_allow_submit(self):
        command = "/to-codex --no-copy"
        ready = "❯\nauto mode on"
        draft = f"❯  {command}\nauto mode on"
        nonbreaking_draft = f"❯\u00a0{command}\nauto mode on"
        narrow_draft = f"❯\u202f{command}\nauto mode on"
        for observed, current, expected in (
            (draft, draft, [command.encode(), b"\r"]),
            (nonbreaking_draft, nonbreaking_draft, [command.encode(), b"\r"]),
            (narrow_draft, narrow_draft, [command.encode(), b"\r"]),
            (f"❯·{command}\nauto mode on", ready, [command.encode()]),
            (f"❯ {command}\nfictional prior result\n{ready}", ready, [command.encode()]),
            (draft, draft + "\nDo you want to use this API key?", [command.encode()]),
            (draft, draft + "\nesc to interrupt", [command.encode()]),
        ):
            with self.subTest(observed=observed, current=current):
                terminal = object.__new__(fixture.WindowsClaude)
                terminal.send = MagicMock()
                terminal.return_view = MagicMock(return_value=current)

                def verify_screen(predicate, stage, **_):
                    if not predicate(ready if stage == "ready composer" else observed):
                        raise fixture.ClaudeScreenTimeout(stage)

                terminal.wait_screen = verify_screen
                if expected[-1] == b"\r":
                    terminal.submit(command)
                else:
                    with self.assertRaises(fixture.ClaudeScreenTimeout):
                        terminal.submit(command)
                self.assertEqual([call.args[0] for call in terminal.send.call_args_list], expected)


class HookFailureProbe(unittest.TestCase):
    def test_instrumentation_only_changes_the_fixture_copy_of_the_windows_hook(self):
        repository = Path(__file__).resolve().parents[1]
        relative = Path("plugins/claudexx/hooks/codex.json")
        original = (repository / relative).read_bytes()
        with tempfile.TemporaryDirectory() as work:
            copy = diagnostic_marketplace(repository, Path(work).resolve())
            self.assertEqual(fixture_hook_command(copy / relative),
                             fixture_hook_command(repository / relative) + STDERR_REDIRECT)
            for path in copy.rglob("*"):
                if path.is_file() and path != copy / relative:
                    self.assertEqual(path.read_bytes(), (repository / path.relative_to(copy)).read_bytes())
        self.assertEqual((repository / relative).read_bytes(), original)

    def test_stderr_classifier_reads_bounded_utf16_without_echoing_content(self):
        with tempfile.TemporaryDirectory() as work:
            workspace = Path(work).resolve()
            error = "Unexpected token fictional marker with project-like text"
            (workspace / HOOK_STDERR).write_bytes((error + ("X" * 5000)).encode("utf-16"))
            result = []
            report_stderr(workspace, result.append)
        self.assertEqual(result, ["Hook stderr sampled bytes: 4096, classified result: shell-unexpected-token"])

    def test_only_the_expected_turn_contributes_allowlisted_hook_diagnostics(self):
        source = Path("fixture-plugin/hooks/codex.json")
        installed = {"eventName": "userPromptSubmit", "trustStatus": "trusted",
                     "source": "plugin", "sourcePath": str(source), "command": "fixture command"}
        server = MagicMock()
        server.request.side_effect = [{"data": [{"hooks": [installed]}]}, {"thread": {"id": "test-thread"}},
                                      {"turn": {"id": "test-turn"}}]
        server.early_events = [
            {"method": "hook/completed", "params": {"threadId": "test-thread", "turnId": "old-turn",
             "run": {"eventName": "userPromptSubmit", "status": "failed", "statusMessage": "timed out"}}},
            {"method": "hook/completed", "params": {"threadId": "test-thread", "turnId": "test-turn",
             "run": {"eventName": "userPromptSubmit", "status": "failed", "source": "plugin", "sourcePath": str(source), "entries": [
                 {"text": "Access is denied with a fictional private output marker"}, {"text": "hook exited with code 9009"}]}}},
        ]
        result = []
        with patch("windows_native_roundtrip.fixture_hook_command", return_value="fixture command"):
            report_hook_failure(server, "test-thread", Path("test-workspace"), source, result.append)
        self.assertEqual(result, ["App Server selected the Windows hook command: True",
                                  "App Server submit hook status: failed, classified result: access-denied, exit-code-9009"])

    def test_unrelated_hook_blocks_the_diagnostic_submission(self):
        server = MagicMock()
        server.request.return_value = {"data": [{"hooks": [{"eventName": "userPromptSubmit",
            "trustStatus": "trusted", "source": "plugin", "sourcePath": "unrelated/hooks.json"}]}]}
        result = []
        report_hook_failure(server, "test-thread", Path("test-workspace"), Path("fixture-plugin/hooks.json"), result.append)
        server.request.assert_called_once_with("hooks/list", {"cwds": ["test-workspace"]}, timeout=5)
        self.assertEqual(result, ["Diagnostic skipped: expected one trusted fixture submit hook."])

    def test_diagnostics_classify_transport_and_malformed_response_failures(self):
        source = Path("fixture-plugin/hooks.json")
        for error in (OSError("private path"), TimeoutError("private message"), AttributeError("private input")):
            with self.subTest(error=type(error).__name__):
                server = MagicMock()
                server.request.side_effect = error
                result = []
                report_hook_failure(server, "test-thread", Path("test-workspace"), source, result.append)
                self.assertEqual(result, [f"App Server diagnostic stopped: {type(error).__name__}"])

    def test_failed_log_cannot_replace_the_original_terminal_error(self):
        terminal_error = fixture.ReturnCommandNotDisplayed(["hook-failed"])
        server = MagicMock()
        logger = MagicMock(side_effect=OSError("private path"))
        with self.assertRaises(fixture.ReturnCommandNotDisplayed) as captured:
            try:
                raise terminal_error
            except fixture.ReturnCommandNotDisplayed as failure:
                describe_failed_push(failure, server, "test-thread", Path("workspace"), Path("hooks.json"), logger)
                raise
        server.request.assert_not_called()
        self.assertIs(captured.exception, terminal_error)


if __name__ == "__main__":
    unittest.main()
