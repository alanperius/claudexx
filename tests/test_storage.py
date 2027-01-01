"""Storage cleanup uses only fabricated private directories and metadata."""

from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

from codexp_cli import history, storage


class StorageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.profile = base / "isolated"
        project = self.profile / "projects" / "-fixture"
        project.mkdir(parents=True)
        self.root = history.private_dir(base / "state")
        self.sessions = history.private_dir(self.root / "sessions")
        self.project = project
        for key, value in (("ROOT", self.root), ("PROFILE", self.profile)):
            active = patch.object(history, key, value)
            active.start()
            self.addCleanup(active.stop)

    def fixture(self):
        directory = history.private_dir(self.sessions / str(uuid.uuid4()))
        archive = directory / "history.sqlite3"
        archive.touch(mode=0o600)
        return directory, archive

    def preview(self, directory):
        with redirect_stdout(io.StringIO()) as out:
            storage.cleanup(["--session", directory.name, "--preview"])
        return out.getvalue()

    def test_preview_confirmation_and_source_protection(self):
        directory, archive = self.fixture()
        other, keep = self.fixture()
        transcript = self.project / (other.name + ".jsonl")
        transcript.touch()
        token = self.preview(directory).split("Confirmation token: ")[-1].strip()
        self.assertIn("protected", self.preview(other))
        self.assertFalse((directory / "lock").exists())
        self.assertTrue(archive.exists())
        with self.assertRaises(history.TransferError):
            storage.cleanup(["--session", directory.name, "--confirm", "incorrect"])
        with redirect_stdout(io.StringIO()):
            storage.cleanup(["--session", directory.name, "--confirm", token])
        self.assertFalse(archive.exists())
        self.assertTrue(keep.exists())
        self.assertTrue(transcript.exists())

    def test_active_lock_and_changed_candidates_are_preserved(self):
        directory, archive = self.fixture()
        token = self.preview(directory).split("Confirmation token: ")[-1].strip()
        command = ["--session", directory.name, "--confirm", token]
        with history.locked(directory), self.assertRaises(history.TransferError):
            storage.cleanup(command)
        archive.write_text("changed fixture")
        with self.assertRaises(history.TransferError):
            storage.cleanup(command)
        self.assertTrue(archive.exists())

    def test_links_and_receipts_are_listed_but_protected(self):
        directory, archive = self.fixture()
        history.atomic_json(directory / "binding.json", {"uuid": directory.name, "thread_id": str(uuid.uuid4()),
                                                          "return_pending": {"receipt": str(uuid.uuid4())}})
        self.assertIn("protected", self.preview(directory))
        with redirect_stdout(io.StringIO()) as out:
            storage.list_storage(details=True)
        self.assertIn("1 links", out.getvalue())
        self.assertIn("pending return_pending", out.getvalue())
        self.assertTrue(archive.exists())

    def test_age_filter_never_touches_other_profiles_or_nested_work(self):
        old, archive = self.fixture()
        recent, keep = self.fixture()
        os.utime(archive, (1, 1))
        unrelated = self.root.parent / "other-state"
        unrelated.mkdir()
        unrelated_file = unrelated / "history.sqlite3"
        unrelated_file.touch()
        nested = recent / "conversation"
        nested.mkdir()
        with redirect_stdout(io.StringIO()) as out:
            storage.cleanup(["--older-than", "90d", "--preview"])
            token = out.getvalue().split("Confirmation token: ")[-1].strip()
        self.assertIn(old.name, out.getvalue())
        self.assertNotIn(recent.name, out.getvalue())
        with redirect_stdout(io.StringIO()):
            storage.cleanup(["--older-than", "90d", "--confirm", token])
        self.assertFalse(archive.exists())
        self.assertTrue(keep.exists())
        self.assertTrue(nested.exists())
        self.assertTrue(unrelated_file.exists())

    def test_inventory_refuses_hardlinked_binding(self):
        directory, _ = self.fixture()
        original = self.root / "external-fixture.json"
        history.atomic_json(original, {"uuid": directory.name})
        os.link(original, directory / "binding.json")
        with self.assertRaisesRegex(history.TransferError, "unshared file"):
            storage.inspect(directory)

    def test_explicit_cleanup_refuses_symlinked_profile_state(self):
        directory, archive = self.fixture()
        alias = self.root.parent / "redirected-state"
        alias.symlink_to(self.root, target_is_directory=True)
        with patch.object(history, "ROOT", alias), self.assertRaises(ValueError):
            self.preview(directory)
        self.assertTrue(archive.exists())

    def test_original_profile_projects_must_be_available(self):
        directory, archive = self.fixture()
        self.project.rename(self.project.with_name("-closed"))
        (self.profile / "projects").rename(self.profile / "hidden-projects")
        with self.assertRaises(history.TransferError):
            self.preview(directory)
        self.assertTrue(archive.exists())

    def test_changed_bytes_with_unchanged_metadata_invalidate_confirmation(self):
        directory, archive = self.fixture()
        archive.write_bytes(b"fixture A")
        info = archive.stat()
        take_snapshot = storage.snapshot

        def coarse_snapshot(current):
            observed = take_snapshot(current)
            if (current.st_dev, current.st_ino) == (info.st_dev, info.st_ino):
                # Both writes can fall in the same ctime tick on Linux.
                return observed._replace(ctime_ns=info.st_ctime_ns)
            return observed

        with patch.object(storage, "snapshot", side_effect=coarse_snapshot):
            token = self.preview(directory).split("Confirmation token: ")[-1].strip()
            archive.write_bytes(b"fixture B")
            os.utime(archive, ns=(info.st_atime_ns, info.st_mtime_ns))
            self.assertEqual(coarse_snapshot(archive.stat()), coarse_snapshot(info))
            with self.assertRaisesRegex(history.TransferError, "archive changed"):
                storage.cleanup(["--session", directory.name, "--confirm", token])
        self.assertEqual(archive.read_bytes(), b"fixture B")

    def test_content_change_on_move_restores_archive(self):
        directory, archive = self.fixture()
        archive.write_bytes(b"fixture A")
        token = self.preview(directory).split("Confirmation token: ")[-1].strip()
        original = archive.stat()
        rename = os.rename

        def move_then_write(src, dst, *, src_dir_fd, dst_dir_fd):
            rename(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
            with os.fdopen(os.open(dst, os.O_WRONLY, dir_fd=dst_dir_fd), "wb") as stream:
                stream.write(b"fixture B")
                stream.flush()
                os.utime(stream.fileno(), ns=(original.st_atime_ns, original.st_mtime_ns))

        with patch.object(storage.os, "rename", side_effect=move_then_write):
            with self.assertRaisesRegex(history.TransferError, "archive contents changed"):
                storage.cleanup(["--session", directory.name, "--confirm", token])
        self.assertEqual(archive.read_bytes(), b"fixture B")
        self.assertEqual(list(self.root.glob(".cleanup-*")), [])

    def test_source_reappearing_during_fingerprint_restores_archive(self):
        directory, archive = self.fixture()
        token = self.preview(directory).split("Confirmation token: ")[-1].strip()
        transcript = self.project / f"{directory.name}.jsonl"
        fingerprint = storage.archive_fingerprint

        def reappear(descriptor, name, expected):
            digest = fingerprint(descriptor, name, expected)
            if name == directory.name:
                transcript.touch()
            return digest

        with (patch.object(storage, "archive_fingerprint", side_effect=reappear),
              patch.object(storage, "directory_stamp", side_effect=lambda info: (info.st_dev, info.st_ino))):
            with self.assertRaisesRegex(history.TransferError, "source projects changed"):
                storage.cleanup(["--session", directory.name, "--confirm", token])
        self.assertTrue(archive.exists())
        self.assertTrue(transcript.exists())

    def test_sources_rechecked_after_every_removal(self):
        defined = sorted([self.fixture(), self.fixture()])
        (first, clear), (second, keep) = defined
        for archive in (clear, keep):
            os.utime(archive, (1, 1))
        transcript = self.project / f"{second.name}.jsonl"
        with redirect_stdout(io.StringIO()) as out:
            storage.cleanup(["--older-than", "90d", "--preview"])
            token = out.getvalue().split("Confirmation token: ")[-1].strip()
        real_sync = os.fsync

        def sync(descriptor):
            real_sync(descriptor)
            transcript.touch()

        with (patch.object(storage.os, "fsync", side_effect=sync), redirect_stdout(io.StringIO()),
              self.assertRaisesRegex(history.TransferError, "removing 1 of 2")):
            storage.cleanup(["--older-than", "90d", "--confirm", token])
        self.assertFalse(clear.exists())
        self.assertTrue(keep.exists())
        self.assertTrue(transcript.exists())
        self.assertNotEqual(first, second)

    def test_archive_reader_blocks_cleanup_without_conflicting_with_transfer_lock(self):
        directory, archive = self.fixture()
        token = self.preview(directory).split("Confirmation token: ")[-1].strip()
        with history.locked(directory), storage.archive_reader(directory):
            self.assertTrue(archive.exists())
        with storage.archive_reader(directory), self.assertRaises(history.TransferError):
            storage.cleanup(["--session", directory.name, "--confirm", token])
        self.assertTrue(archive.exists())

    def test_shared_lookup_does_not_require_write_permission_after_transfer(self):
        directory, archive = self.fixture()
        with storage.archive_reader(directory):
            self.assertTrue(archive.exists())
        original = storage.os.open
        attempts = []

        def readonly(name, flags, *args, **kwargs):
            if name == "archive-access.lock":
                attempts.append(flags)
                if flags & (os.O_RDWR | os.O_WRONLY | os.O_CREAT):
                    raise PermissionError("fixture does not allow writing the lock")
            return original(name, flags, *args, **kwargs)

        with patch.object(storage.os, "open", side_effect=readonly), storage.archive_reader(directory):
            self.assertTrue(archive.exists())
        self.assertEqual(len(attempts), 1)
        self.assertTrue(attempts[0] & os.O_NOFOLLOW)

    def test_project_root_swap_during_scan_preserves_archive(self):
        directory, archive = self.fixture()
        token = self.preview(directory).split("Confirmation token: ")[-1].strip()
        projects = self.profile / "projects"
        original = storage.source_snapshot

        def replace(path, descriptor, sid):
            result = original(path, descriptor, sid)
            if path == projects and (directory / "archive-access.lock").exists():
                projects.rename(self.profile / "moved-projects")
                projects.mkdir()
            return result

        with patch.object(storage, "source_snapshot", side_effect=replace), self.assertRaises((history.TransferError, OSError)):
            storage.cleanup(["--session", directory.name, "--confirm", token])
        self.assertTrue(archive.exists())

    def test_session_swap_between_check_and_unlink_preserves_original(self):
        directory, archive = self.fixture()
        token = self.preview(directory).split("Confirmation token: ")[-1].strip()
        renamed = self.sessions / str(uuid.uuid4())
        original = storage.verify_path

        def replace(path, descriptor):
            original(path, descriptor)
            if path == directory and directory.exists() and not renamed.exists():
                directory.rename(renamed)
                history.private_dir(directory)
        with patch.object(storage, "verify_path", side_effect=replace), self.assertRaises(history.TransferError):
            storage.cleanup(["--session", directory.name, "--confirm", token])
        self.assertTrue((renamed / archive.name).exists())

    def test_source_can_reappear_in_an_already_examined_project(self):
        directory, archive = self.fixture()
        second = self.project.with_name('-other-fixture')
        second.mkdir()
        token = self.preview(directory).split('Confirmation token: ')[-1].strip()
        names = sorted((self.project.name, second.name))
        original = storage.os.open

        def make_source(name, flags, *args, **kwargs):
            if name == names[1] and (directory / 'archive-access.lock').exists():
                (self.project.parent / names[0] / (directory.name + '.jsonl')).touch()
            return original(name, flags, *args, **kwargs)

        original_list = os.listdir
        with (patch.object(storage.os, 'open', side_effect=make_source),
              patch.object(storage.os, 'listdir', side_effect=lambda path: sorted(original_list(path))),
              self.assertRaises((history.TransferError, OSError))):
            storage.cleanup(['--session', directory.name, '--confirm', token])
        self.assertTrue(archive.exists())

    def test_final_unlink_failure_restores_and_recovery_inventory_is_discoverable(self):
        directory, archive = self.fixture()
        token = self.preview(directory).split("Confirmation token: ")[-1].strip()
        real_unlink = os.unlink
        failed = False

        def unlink(name, *args, **kwargs):
            nonlocal failed
            if name == directory.name and not failed:
                failed = True
                raise OSError("synthetic filesystem error")
            return real_unlink(name, *args, **kwargs)

        with patch.object(storage.os, "unlink", side_effect=unlink), self.assertRaises(history.TransferError):
            storage.cleanup(["--session", directory.name, "--confirm", token])
        self.assertTrue(archive.exists())
        self.assertEqual(list(storage.recoverable_archives()), [])
        vault = history.private_dir(self.root / (".cleanup-" + uuid.uuid4().hex))
        target = vault / directory.name
        target.touch(mode=0o600)
        with redirect_stdout(io.StringIO()) as out:
            storage.list_storage(details=True)
        self.assertIn(str(target), out.getvalue())

    def test_new_project_during_final_revalidation_preserves_archive(self):
        directory, archive = self.fixture()
        token = self.preview(directory).split("Confirmation token: ")[-1].strip()
        real_stat = os.stat
        recreated = self.project.with_name("-new-project")
        created = False

        def check(name, *args, **kwargs):
            nonlocal created
            result = real_stat(name, *args, **kwargs)
            if name == self.project.name and not created and not archive.exists():
                created = True
                recreated.mkdir()
                (recreated / f"{directory.name}.jsonl").touch()
            return result

        with patch.object(storage.os, "stat", side_effect=check), self.assertRaises(history.TransferError):
            storage.cleanup(["--session", directory.name, "--confirm", token])
        self.assertTrue(created)
        self.assertTrue(archive.exists())

    def test_persistent_unlink_failure_reports_restored_archive_and_other_recovery(self):
        directory, archive = self.fixture()
        token = self.preview(directory).split("Confirmation token: ")[-1].strip()
        real_unlink = os.unlink

        def unlink(name, *args, **kwargs):
            if name == directory.name:
                raise OSError("persistent synthetic filesystem error")
            return real_unlink(name, *args, **kwargs)

        with (patch.object(storage.os, "unlink", side_effect=unlink),
              self.assertRaisesRegex(history.TransferError, "was restored.*extra link")):
            storage.cleanup(["--session", directory.name, "--confirm", token])
        self.assertTrue(archive.exists())
        vault = history.private_dir(self.root / (".cleanup-" + uuid.uuid4().hex))
        target = vault / str(uuid.uuid4())
        target.touch(mode=0o600)
        with redirect_stdout(io.StringIO()) as out:
            storage.list_storage(details=True)
        self.assertIn("restored, extra link retained", out.getvalue())
        self.assertIn(str(target), out.getvalue())
