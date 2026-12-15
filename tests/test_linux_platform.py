"""Linux paths and clipboard selection without a real display or agent."""

import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from codexp_cli import codexp, platform_paths


class LinuxPlatform(unittest.TestCase):
    def setUp(self):
        for mock in (
            patch.object(platform_paths.sys, "platform", "linux"),
            patch.dict(os.environ, {}, clear=True),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def test_xdg_state_only_accepts_absolute_paths(self):
        fixture_home = Path("/fictional/home")
        with patch.object(platform_paths.Path, "home", return_value=fixture_home):
            self.assertEqual(platform_paths.default_state(), fixture_home / ".local/state/codexp")
            with patch.dict(os.environ, {"XDG_STATE_HOME": "relative/state"}):
                self.assertEqual(platform_paths.default_state(), fixture_home / ".local/state/codexp")
            with patch.dict(os.environ, {"XDG_STATE_HOME": "/fictional/custom state"}):
                self.assertEqual(platform_paths.default_state(), Path("/fictional/custom state/codexp"))

    def test_headless_leaves_clipboard_alone(self):
        with patch.object(platform_paths.shutil, "which", side_effect=lambda name: "/fixture/" + name):
            self.assertEqual(platform_paths.clipboard_commands(), (None, None))
        with patch.object(codexp.subprocess, "run") as run:
            self.assertFalse(codexp.copy_launch_command("claude --resume synthetic"))
            run.assert_not_called()

    def test_prefers_wayland_pair_when_both_displays_exist(self):
        with (patch.dict(os.environ, {"WAYLAND_DISPLAY": "fictional-wayland", "DISPLAY": ":1"}),
              patch.object(platform_paths.shutil, "which", side_effect=lambda name: "/fixture/" + name)):
            self.assertEqual(platform_paths.clipboard_commands(), (
                ("/fixture/wl-copy", "--type", "text/plain;charset=utf-8"),
                ("/fixture/wl-paste", "--no-newline", "--type", "text"),
            ))

    def test_wayland_without_reader_can_use_x11_clipboard(self):
        tools = {"wl-copy": "/fixture/wl-copy", "xclip": "/fixture/xclip"}
        with (patch.dict(os.environ, {"WAYLAND_DISPLAY": "fictional-wayland", "DISPLAY": ":1"}),
              patch.object(platform_paths.shutil, "which", side_effect=tools.get)):
            self.assertEqual(platform_paths.clipboard_commands(), (
                ("/fixture/xclip", "-selection", "clipboard", "-in"),
                ("/fixture/xclip", "-selection", "clipboard", "-out"),
            ))

    def test_xsel_fallback_uses_clipboard_selection(self):
        with (patch.dict(os.environ, {"DISPLAY": ":2"}),
              patch.object(platform_paths.shutil, "which", side_effect={"xsel": "/fixture/xsel"}.get)):
            self.assertEqual(platform_paths.clipboard_commands(), (
                ("/fixture/xsel", "--clipboard", "--input"),
                ("/fixture/xsel", "--clipboard", "--output"),
            ))

    def test_requires_exact_readback_and_never_tries_another_writer(self):
        text = "claude --resume fictional-é\n"
        writer, reader = ("/fixture/write",), ("/fixture/read",)
        success = subprocess.CompletedProcess(writer, 0)
        with (patch.object(platform_paths, "clipboard_commands", return_value=(writer, reader)),
              patch.object(codexp.subprocess, "run", return_value=success) as run,
              patch.object(codexp, "clipboard_matches", return_value=False) as readback):
            self.assertFalse(codexp.copy_launch_command(text))
            self.assertEqual(run.call_args.args[0], writer)
            self.assertEqual(run.call_args.kwargs["input"], text.encode())
            self.assertEqual(run.call_args.kwargs["stdout"], subprocess.DEVNULL)
            run.assert_called_once()
            readback.assert_called_once_with(reader, text.encode())
            run.reset_mock()
            readback.reset_mock()
            run.return_value = subprocess.CompletedProcess(writer, 1)
            self.assertFalse(codexp.copy_launch_command(text))
            run.assert_called_once()
            readback.assert_not_called()

    def test_requires_eof_with_exact_bytes_and_bounds_large_reads(self):
        expected = "fictional-é\n".encode()
        reader = (sys.executable, "-I", "-B", "-c")
        for code, result, timeout in (
            (f"import os; os.write(1, {expected!r})", True, 2),
            (f"import os; os.write(1, {expected.rstrip()!r})", False, 2),
            (f"import os; os.write(1, {expected!r} + b'x' * 8_000_000)", False, 2),
            (f"import os, time; os.write(1, {expected!r}); time.sleep(20)", False, 0.3),
            (f"import os, sys; os.write(1, {expected!r}); sys.exit(1)", False, 2),
        ):
            with self.subTest(result=result, code=code):
                self.assertIs(codexp.clipboard_matches((*reader, code), expected, timeout=timeout), result)
