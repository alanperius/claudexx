"""Synthetic tests for the WSL private-storage mount check."""

import contextlib
import io
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from codexp_cli import bridge, codex_plugin, codexp, history, platform_paths


FD_INFO = "pos:\t0\nflags:\t0100000\nmnt_id:\t42\nino:\t606\n"
MOUNT_INFO = (
    "41 22 8:9 / / rw - ext4 /dev/mapper/root rw,relatime\n"
    "42 41 0:27 /fixture /arbitrary/bind rw - 9p drvfs rw,aname=drvfs,metadata\n"
    "43 42 0:39 / /arbitrary/bind/nested rw - tmpfs tmpfs rw\n"
)


class WslPrivateStorageTests(unittest.TestCase):
    def test_selects_mount_of_open_descriptor_under_bind(self):
        self.assertEqual(platform_paths.descriptor_mount_type(FD_INFO, MOUNT_INFO), "9p")
        self.assertEqual(platform_paths.descriptor_mount_type(FD_INFO.replace("42", "43"), MOUNT_INFO), "tmpfs")

    def test_rejects_missing_or_ambiguous_mount_records(self):
        for info, mounts in (("", MOUNT_INFO), ("mnt_id: ４２\n", MOUNT_INFO),
                             (FD_INFO + FD_INFO, MOUNT_INFO), (FD_INFO, ""),
                             (FD_INFO, "42 malformed\n"), (FD_INFO, MOUNT_INFO + MOUNT_INFO)):
            with self.subTest(info=info, mounts=mounts), self.assertRaisesRegex(platform_paths.TransferError, "could not verify"):
                platform_paths.descriptor_mount_type(info, mounts)

    def test_leaves_non_wsl_paths_to_existing_validation(self):
        requested = Path("a-path-for-existing-validation")
        with patch.object(platform_paths, "is_wsl", return_value=False), patch.object(platform_paths.os, "open") as opened:
            self.assertIs(platform_paths.require_wsl_guest_path(requested), requested)
        opened.assert_not_called()

    def test_wsl_rejects_a_relative_state_location_without_opening_it(self):
        with patch.object(platform_paths, "is_wsl", return_value=True), patch.object(platform_paths.os, "open") as opened:
            with self.assertRaisesRegex(platform_paths.TransferError, "absolute guest path"):
                platform_paths.require_wsl_guest_path(Path("relative"))
        opened.assert_not_called()

    def test_disallowed_directory_is_rejected_before_creating_a_lock(self):
        def refuse(descriptor):
            self.assertTrue(stat.S_ISDIR(os.fstat(descriptor).st_mode))
            raise history.TransferError("fixture mount refused")

        with tempfile.TemporaryDirectory() as name:
            directory = Path(name).resolve(strict=True)
            with (patch.object(history, "is_wsl", return_value=True),
                  patch.object(history, "require_guest_mount", side_effect=refuse) as verify,
                  self.assertRaisesRegex(history.TransferError, "fixture mount refused")):
                with history.locked(directory):
                    self.fail("The lock scope was entered")
            verify.assert_called_once()
            self.assertFalse((directory / "lock").exists())

    def test_disallowed_receipt_descriptor_is_rejected_before_reading_text(self):
        def refuse(descriptor):
            self.assertTrue(stat.S_ISREG(os.fstat(descriptor).st_mode))
            self.assertEqual(os.lseek(descriptor, 0, os.SEEK_CUR), 0)
            raise history.TransferError("fixture segment refused")

        receipt = "00000000-0000-4000-8000-000000000001"
        with tempfile.TemporaryDirectory() as name:
            directory = Path(name).resolve(strict=True)
            path = bridge.delta_path(directory, receipt)
            history.atomic_json(path, {"fixture": "data"})
            with (patch.object(history, "is_wsl", return_value=True),
                  patch.object(history, "require_guest_mount", side_effect=refuse) as verify,
                  self.assertRaisesRegex(history.TransferError, "fixture segment refused")):
                bridge.read_delta(directory, receipt)
            verify.assert_called_once()
            self.assertTrue(path.is_file())

    def test_actionable_mount_refusal_at_cli_and_codex_hook(self):
        reason = "Keep private Claudexx and agent data on the WSL guest filesystem. The mounted data was preserved."
        signal = platform_paths.TransferError(reason)
        self.assertIs(history.TransferError, platform_paths.TransferError)
        stderr = io.StringIO()
        with (patch.object(platform_paths, "private_state", side_effect=signal),
              patch("sys.argv", ["codexp", "storage"]), contextlib.redirect_stderr(stderr)):
            self.assertEqual(codexp.entry(), 1)
        self.assertIn(reason, stderr.getvalue())
        with patch.object(codexp, "codex_home", side_effect=signal):
            result = codex_plugin.hook_result({"session_id": "00000000-0000-4000-8000-000000000001", "turn_id": "a"}, copy=False)
        self.assertFalse(result["continue"])
        self.assertIn(reason, result["systemMessage"])
