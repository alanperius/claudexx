"""Opt-in NTFS checks for the native Windows isolation primitives."""

import ctypes
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from codexp_cli import bridge, windows_files as win

FILE_CASE_SENSITIVE_INFO = 23
file_info_ex = win.api(win.kernel, "GetFileInformationByHandleEx", win.BOOL, win.HANDLE,
                       ctypes.c_int, win.PTR, win.DWORD)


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

    def test_records_ntfs_identity_for_unicode_case_pairs(self):
        pairs = (("Project", "project"), ("İ", "i\u0307"), ("K", "k"))
        with win.private_root(self.private, create=True):
            pass
        for index, (first, second) in enumerate(pairs):
            with self.subTest(pair=index):
                group = self.private / f"case-{index}"
                with win.private_root(group, create=True):
                    pass
                with win.opened(group, directory=True) as (handle, _):
                    flags = win.DWORD()
                    win.require_ok(file_info_ex(handle, FILE_CASE_SENSITIVE_INFO, ctypes.byref(flags), ctypes.sizeof(flags)))
                    self.assertEqual(flags.value, 0)
                left, right = group / first, group / second
                with win.private_root(left, create=True) as left_id:
                    pass
                with win.private_root(right, create=True) as right_id:
                    pass
                self.assertEqual(left_id == right_id, left.samefile(right))
                print(f"NTFS directory identity for case pair {index}: "
                      + ("same" if left_id == right_id else "distinct"), flush=True)

    def test_publishes_and_reads_a_long_unicode_storage_path(self):
        directory = self.private
        with win.private_root(directory, create=True):
            pass
        for index in range(4):
            directory /= f"segment-{index}-" + "é" * 60
            with win.private_root(directory, create=True):
                pass
        destination = directory / "private state.json"
        self.assertGreater(len(str(destination)), 260)
        with win.locked_file(directory / "lock"):
            win.atomic_write(destination, b"synthetic long path")
        with win.private_file(destination):
            with win.opened(destination) as (handle, _), win.binary_stream(handle) as stream:
                self.assertEqual(stream.read(), b"synthetic long path")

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

    def create_junction(self, junction, target):
        fixture_env = {**os.environ, "CLAUDEXX_JUNCTION": str(junction),
                       "CLAUDEXX_JUNCTION_TARGET": str(target)}
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                        "New-Item -ItemType Junction -Path $env:CLAUDEXX_JUNCTION "
                        "-Target $env:CLAUDEXX_JUNCTION_TARGET -ErrorAction Stop | Out-Null"],
                       check=True, env=fixture_env, timeout=30)

    def test_rejects_junction_to_another_owned_directory(self):
        with win.private_root(self.private, create=True):
            pass
        junction = self.directory / "fixture junction"
        self.create_junction(junction, self.private)
        try:
            with self.assertRaises(ValueError), win.private_root(junction):
                self.fail("A junction must not redirect a private root")
        finally:
            junction.rmdir()

    def test_rollout_containment_uses_the_physical_home_for_extended_paths(self):
        home = self.directory / "Codex home résumé"
        sessions = home / "sessions"
        sessions.mkdir(parents=True)
        rollout = sessions / "rollout.jsonl"
        rollout.write_bytes(b"synthetic rollout")
        for spelling in (str(rollout), win.native_path(rollout)):
            self.assertTrue(win.rollout_in_home(spelling, home))
            self.assertTrue(bridge.matches_reported_storage({"path": spelling}, home))

        other = self.directory / "Another Codex home"
        other.mkdir()
        foreign = other / rollout.name
        foreign.write_bytes(b"unrelated synthetic rollout")
        self.assertFalse(win.rollout_in_home(win.native_path(foreign), home))
        self.assertFalse(bridge.matches_reported_storage({"path": win.native_path(foreign)}, home))
        self.assertFalse(bridge.matches_reported_storage({"path": str(rollout), "ephemeral": True}, home))

        junction = home / "alias"
        self.create_junction(junction, other)
        try:
            with self.assertRaises(ValueError):
                win.rollout_in_home(win.native_path(junction / foreign.name), home)
        finally:
            junction.rmdir()
        twin = sessions / "hardlink.jsonl"
        os.link(foreign, twin)
        with self.assertRaises(ValueError):
            win.rollout_in_home(win.native_path(twin), home)
        self.assertFalse(win.rollout_in_home(win.native_path(home) + "\\sessions\\..\\rollout.jsonl", home))

    def test_preserves_createfile_failure_when_releasing_descriptor(self):
        with win.private_root(self.private, create=True):
            with self.assertRaises(PermissionError) as raised:
                with win.opened(self.private, disposition=win.OPEN_ALWAYS, writable=True):
                    self.fail("A directory cannot be opened as a lock file")
        self.assertEqual(raised.exception.winerror, 5)

    def test_atomic_write_replaces_private_state_and_keeps_previous_bytes_on_error(self):
        with win.private_root(self.private, create=True):
            pass
        path = self.private / "state ü.json"
        with win.locked_file(self.private / "lock"):
            win.atomic_write(path, b"prior")
            with patch.object(win.os, "fsync", side_effect=OSError("synthetic disk failure")):
                with self.assertRaisesRegex(OSError, "synthetic disk failure"):
                    win.atomic_write(path, b"interrupted")
            self.assertEqual(path.read_bytes(), b"prior")
            self.assertFalse(list(self.private.glob(".state-*")))
            with win.private_file(path):
                # Native handle denies deletion while a reader is pinned.
                with self.assertRaises(OSError):
                    win.atomic_write(path, b"while pinned")
                self.assertEqual(path.read_bytes(), b"prior")
            win.atomic_write(path, b"committed")
            with win.private_file(path):
                self.assertEqual(path.read_bytes(), b"committed")

    def test_destination_replaced_during_flush_fails_closed(self):
        with win.private_root(self.private, create=True):
            pass
        destination = self.private / "state.json"
        outside = self.directory / "unrelated fixture"
        outside.write_bytes(b"outside")
        fsync = os.fsync

        def swap_destination(descriptor):
            fsync(descriptor)
            destination.rename(destination.with_suffix(".prior"))
            os.link(outside, destination)

        with win.locked_file(self.private / "lock"):
            win.atomic_write(destination, b"prior")
            with patch.object(win.os, "fsync", side_effect=swap_destination):
                with self.assertRaisesRegex(ValueError, "hard link"):
                    win.atomic_write(destination, b"unsafe")
        self.assertEqual(outside.read_bytes(), b"outside")
        self.assertEqual(destination.with_suffix(".prior").read_bytes(), b"prior")
        self.assertFalse(list(self.private.glob(".state-*")))

    def test_publication_holds_the_temporary_file_against_rename_and_write(self):
        with win.private_root(self.private, create=True):
            pass
        destination = self.private / "state.json"
        publish = win.rename_open_file

        def try_swap(handle, path, *, replace):
            paths = tuple(self.private.glob(".state-*"))
            self.assertEqual(len(paths), 1)
            with self.assertRaises(PermissionError):
                paths[0].rename(self.private / "moved")
            with self.assertRaises(PermissionError):
                paths[0].write_bytes(b"outside")
            publish(handle, path, replace=replace)

        with win.locked_file(self.private / "lock"), patch.object(win, "rename_open_file", side_effect=try_swap):
            win.atomic_write(destination, b"committed")
        self.assertEqual(destination.read_bytes(), b"committed")
        self.assertFalse(list(self.private.glob(".state-*")))

    def test_publish_does_not_replace_a_destination_created_after_inspection(self):
        with win.private_root(self.private, create=True):
            pass
        destination = self.private / "state.json"
        publish = win.rename_open_file

        def create_destination(handle, path, *, replace):
            path.write_bytes(b"competing state")
            publish(handle, path, replace=replace)

        with win.locked_file(self.private / "lock"), patch.object(win, "rename_open_file", side_effect=create_destination):
            with self.assertRaises(FileExistsError):
                win.atomic_write(destination, b"new state")
        self.assertEqual(destination.read_bytes(), b"competing state")
        self.assertFalse(list(self.private.glob(".state-*")))

    def test_late_hardlink_replacement_cannot_write_into_external_file(self):
        with win.private_root(self.private, create=True):
            pass
        destination = self.private / "state.json"
        outside = self.directory / "unrelated fixture"
        outside.write_bytes(b"outside")
        identity = outside.stat().st_ino
        publish = win.rename_open_file

        def late_hardlink(handle, path, *, replace):
            path.rename(path.with_suffix(".prior"))
            os.link(outside, path)
            publish(handle, path, replace=replace)

        with win.locked_file(self.private / "lock"):
            win.atomic_write(destination, b"prior")
            with patch.object(win, "rename_open_file", side_effect=late_hardlink):
                try:
                    win.atomic_write(destination, b"new state")
                except PermissionError:
                    self.assertEqual(destination.stat().st_ino, identity)
                else:
                    self.assertNotEqual(destination.stat().st_ino, identity)
                    self.assertEqual(destination.read_bytes(), b"new state")
        self.assertEqual(outside.stat().st_ino, identity)
        self.assertEqual(outside.read_bytes(), b"outside")
        self.assertEqual(destination.with_suffix(".prior").read_bytes(), b"prior")
        self.assertFalse(list(self.private.glob(".state-*")))

    def test_late_junction_cannot_redirect_publication(self):
        with win.private_root(self.private, create=True):
            pass
        destination = self.private / "state.json"
        outside = self.directory / "other project"
        outside.mkdir()
        sentinel = outside / "sentinel"
        sentinel.write_bytes(b"outside")
        identity = outside.stat().st_ino
        publish = win.rename_open_file

        def late_junction(handle, path, *, replace):
            path.rename(path.with_suffix(".prior"))
            self.create_junction(path, outside)
            try:
                publish(handle, path, replace=replace)
            finally:
                path.rmdir()

        with win.locked_file(self.private / "lock"):
            win.atomic_write(destination, b"prior")
            with patch.object(win, "rename_open_file", side_effect=late_junction):
                with self.assertRaises(PermissionError):
                    win.atomic_write(destination, b"new state")
        self.assertEqual(outside.stat().st_ino, identity)
        self.assertEqual(list(outside.iterdir()), [sentinel])
        self.assertEqual(sentinel.read_bytes(), b"outside")
        self.assertEqual(destination.with_suffix(".prior").read_bytes(), b"prior")
        self.assertFalse(list(self.private.glob(".state-*")))

    def test_stream_reads_current_bytes_without_any_write_access(self):
        with win.private_root(self.private, create=True):
            pass
        source = self.private / "fixture.jsonl"
        with win.locked_file(self.private / "lock"):
            win.atomic_write(source, b"one\ntwo\n")
        with win.source_stream(source) as (stream, identity):
            self.assertEqual(stream.readline(), b"one\n")
            with source.open("wb") as writer:
                writer.write(b"one\nnew\n")
            self.assertEqual(stream.readline(), b"new\n")
            stream.seek(0)
            self.assertEqual(hashlib.sha256(stream.read()).digest(), hashlib.sha256(b"one\nnew\n").digest())
            with self.assertRaises(OSError):
                stream.write(b"unsafe")
            with win.private_file(source) as reopened:
                self.assertEqual(identity, reopened)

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
