"""Private link routing and clipboard tests for the native command hook."""

import contextlib
import io
import json
from pathlib import Path
import runpy
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

from codexp_cli import codex_plugin as plugin, history as h, platform_paths


class CodexPluginTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.base = h.private_dir(self.root / "archive")
        self.profiles = h.private_dir(self.base / "profiles")
        self.home = h.private_dir(self.root / "Codex home")
        self.thread = str(uuid.uuid4())
        paths = patch.object(platform_paths, "private_state", return_value=self.base)
        paths.start()
        self.addCleanup(paths.stop)

    def link(self, name="first Claude", *, home=None, origin=True):
        profile = self.root / name
        profile.mkdir()
        (profile / "projects").mkdir()
        folder = h.private_dir(platform_paths.profile_state(self.base, profile))
        sessions = h.private_dir(folder / "sessions")
        sid = str(uuid.uuid4())
        binding = h.private_dir(sessions / sid) / "binding.json"
        value = {"uuid": sid, "thread_id": self.thread, "codex_home": str(home or self.home)}
        if origin:
            value["origin_profile"] = str(profile)
        h.atomic_json(binding, value)
        return profile

    def test_selects_exact_thread_in_the_current_home_and_rejects_ambiguity(self):
        first = self.link()
        other_home = h.private_dir(self.root / "other home")
        self.link("other Claude", home=other_home)
        self.assertEqual(plugin.bound_origin(self.thread, self.home)[0], first)
        self.link("ambiguous Claude")
        with self.assertRaisesRegex(h.TransferError, "No unique"):
            plugin.bound_origin(self.thread, self.home)

    def test_beta6_link_requires_reconfirmation_and_never_guesses_profile(self):
        self.link(origin=False)
        with self.assertRaisesRegex(h.TransferError, "Run /to-codex once"):
            plugin.bound_origin(self.thread, self.home)

    def test_bad_json_shape_in_other_profile_does_not_break_exact_binding(self):
        first = self.link()
        other = self.link("damaged profile")
        path, = platform_paths.profile_state(self.base, other).glob("sessions/*/binding.json")
        h.atomic_json(path, [])
        self.assertEqual(plugin.bound_origin(self.thread, self.home)[0], first)

    def test_timeout_and_unexpected_failures_stop_the_local_command(self):
        for error in (TimeoutError(), AttributeError()):
            with self.subTest(error=type(error).__name__), patch.object(plugin, "outcome", side_effect=error):
                result = plugin.hook_result({}, copy=False)
            self.assertFalse(result["continue"])
            self.assertTrue(result["systemMessage"].startswith("Claudexx —"))

    def test_outer_deadline_escapes_recovery_handlers_and_stops_before_inference(self):
        entry = Path(__file__).resolve().parents[1] / "plugins" / "claudexx" / "hooks" / "codex-return.py"
        command = runpy.run_path(str(entry))
        event = {"hook_event_name": "UserPromptSubmit", "prompt": "$to-claude"}

        def delayed(*_, **__):
            try:
                signal.raise_signal(signal.SIGALRM)
            except Exception:
                self.fail("A recoverable error handler swallowed the hard deadline")

        stream = io.StringIO()
        original_handler = signal.getsignal(signal.SIGALRM)
        try:
            with (patch.object(sys, "stdin", io.StringIO(json.dumps(event))),
                  patch.object(plugin, "outcome", side_effect=delayed),
                  contextlib.redirect_stdout(stream)):
                command["main"]()
        finally:
            signal.signal(signal.SIGALRM, original_handler)
        result = json.loads(stream.getvalue())
        self.assertFalse(result["continue"])
        self.assertIn("Preparation timed out", result["systemMessage"])

    def test_refused_clipboard_keeps_only_the_native_command_visible(self):
        profile = self.link()
        event = {"session_id": self.thread, "turn_id": str(uuid.uuid4())}
        command = f"fixture-claude --resume {uuid.uuid4()}"
        packet = {"command": command, "available": True, "receipt": "synthetic receipt", "claude_alias": "fixture-claude",
                  "claude_alias_source": "saved", "codex_alias": "codex", "codex_alias_source": "saved",
                  "record_count": 3, "reused": False}
        with (patch.object(plugin.codexp, "codex_home", return_value=self.home),
              patch.object(plugin.codexp, "configure") as configure,
              patch.object(plugin.codexp, "prepare_return", return_value=packet) as prepare,
              patch.object(plugin.codexp, "copy_launch_command", return_value=False) as clipboard):
            result = plugin.hook_result(event, copy=True)
            recovery = plugin.hook_result(event, copy=False, show_receipt=True)
        self.assertEqual(configure.call_count, 2)
        configure.assert_called_with(profile=profile)
        self.assertEqual(prepare.call_args.kwargs["hook_turn"], event["turn_id"])
        clipboard.assert_called_once_with(command)
        self.assertFalse(result["continue"])
        self.assertIn("Status: Ready for your next message", result["systemMessage"])
        self.assertIn("Claude already open? Switch to the original Claude tab and continue chatting.", result["systemMessage"])
        self.assertNotIn("run /to-claude", result["systemMessage"])
        self.assertIn("Send your next message in the resumed Claude session", result["systemMessage"])
        self.assertNotIn("synthetic receipt", result["systemMessage"])
        self.assertIn("synthetic receipt", recovery["systemMessage"])
        self.assertIn("Clipboard: Manual copy needed", result["systemMessage"])
        self.assertIn(command, result["systemMessage"].splitlines())

    def test_unrelated_prompt_remains_silent_without_resolving_any_state(self):
        entry = Path(__file__).resolve().parents[1] / "plugins" / "claudexx" / "hooks" / "codex-return.py"
        example = {"hook_event_name": "UserPromptSubmit", "prompt": "Explain $to-claude in one sentence"}
        result = subprocess.run([sys.executable, "-I", "-B", entry], input=json.dumps(example),
                                text=True, capture_output=True, check=True, timeout=5,
                                env={"CODEXP_HOME": str(self.root / "missing")})
        self.assertEqual(result.stdout, "")
