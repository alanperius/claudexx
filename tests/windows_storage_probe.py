"""Opt-in NTFS checks for the native Windows isolation primitives."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from codexp_cli import windows_files as win


class NativeWindowsStorage(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="claudexx-ntfs-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        self.private = self.directory / "Private fixture résumé"

    def test_owner_only_directory_and_file_identity(self):
        with win.private_root(self.private, create=True) as identity:
            with win.private_root(self.private) as pinned:
                self.assertEqual(identity, pinned)
            with win.locked_file(self.private / "lock") as lock_id:
                self.assertNotEqual(lock_id, identity)
                self.assertEqual(lock_id.volume, identity.volume)
        with win.locked_file(self.private / "lock") as reopened:
            self.assertEqual(reopened, lock_id)

    def test_rejects_directory_or_file_streams_and_device_names(self):
        for suffix in ("session:alternate", "CON.txt", "a. ", "foo\0bar"):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                win.local_ntfs(self.private / suffix)
        with self.assertRaises(ValueError):
            win.local_ntfs(Path(r"\\server\share\data"))

    def test_refuses_a_grant_to_everyone(self):
        with win.private_root(self.private, create=True):
            pass
        subprocess.run(["icacls", str(self.private), "/grant", "*S-1-1-0:(R)"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        with self.assertRaises(ValueError), win.private_root(self.private):
            self.fail("A shared DACL must never be treated as private")

    def test_rejects_junction_to_another_owned_directory(self):
        with win.private_root(self.private, create=True):
            pass
        junction = self.directory / "fixture junction"
        fixture_env = {
            **os.environ,
            "CLAUDEXX_JUNCTION": str(junction),
            "CLAUDEXX_JUNCTION_TARGET": str(self.private),
        }
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                        "New-Item -ItemType Junction -Path $env:CLAUDEXX_JUNCTION "
                        "-Target $env:CLAUDEXX_JUNCTION_TARGET -ErrorAction Stop | Out-Null"],
                       check=True, env=fixture_env, timeout=10)
        try:
            with self.assertRaises(ValueError), win.private_root(junction):
                self.fail("A junction must not redirect a private root")
        finally:
            junction.rmdir()

    def test_preserves_createfile_failure_when_releasing_descriptor(self):
        with win.private_root(self.private, create=True):
            with self.assertRaises(PermissionError) as raised:
                with win.opened(self.private, create=True):
                    self.fail("A directory cannot be opened as a lock file")
        self.assertEqual(raised.exception.winerror, 5)

    def test_refuses_hardlinks_before_locking(self):
        with win.private_root(self.private, create=True):
            pass
        lock = self.private / "lock"
        lock.touch()
        os.link(lock, self.private / "unexpected")
        with self.assertRaises(ValueError), win.locked_file(lock):
            self.fail("A hardlinked file must never be used as a lock")

    def test_pinned_directory_cannot_be_renamed_during_access(self):
        with win.private_root(self.private, create=True):
            with self.assertRaises(PermissionError):
                self.private.rename(self.directory / "attempted move")

    def test_lock_conflict_is_cross_process_and_shared_leases_can_coexist(self):
        with win.private_root(self.private, create=True):
            pass
        path = self.private / "lock"
        command = [sys.executable, "-B", __file__, "--attempt-lock", str(path)]
        with win.locked_file(path):
            result = subprocess.run(command, timeout=10)
            self.assertEqual(result.returncode, 10)
        with win.locked_file(path, shared=True):
            self.assertEqual(subprocess.run(command + ["--shared"], timeout=10).returncode, 0)
            self.assertEqual(subprocess.run(command, timeout=10).returncode, 10)
        self.assertEqual(subprocess.run(command, timeout=10).returncode, 0)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--attempt-lock":
        try:
            with win.locked_file(Path(sys.argv[2]), shared="--shared" in sys.argv[3:]):
                pass
        except BlockingIOError:
            raise SystemExit(10) from None
    else:
        unittest.main()
