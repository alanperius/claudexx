"""Check failure/cleanup paths without creating any local Windows accounts."""

import ctypes
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

import windows_temporary_account as fixture


class TemporaryAccountCleanup(unittest.TestCase):
    def test_guest_cleanup_clears_readonly_packs_only_in_the_verified_catalogs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "guest"
            for pack_dir in (
                root / "public HTTPS fixture/codex/.tmp/marketplaces/claudexx-local/.git/objects/pack",
                root / "public HTTPS fixture/direct-checkout/.git/objects/pack",
            ):
                pack_dir.mkdir(parents=True)
                pack = pack_dir / f"pack-{'a' * 40}.idx"
                pack.write_bytes(b"synthetic fixture")
                pack.chmod(stat.S_IREAD)
            fixture.remove_guest_directories(root)
            self.assertFalse(root.exists())

    def test_guest_cleanup_keeps_readonly_files_outside_the_known_git_pack_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "guest"
            root.mkdir()
            unrelated = root / f"pack-{'b' * 40}.idx"
            unrelated.write_bytes(b"unrelated fixture")
            unrelated.chmod(stat.S_IREAD)
            try:
                with self.assertRaises(PermissionError):
                    fixture.remove_guest_directories(root)
                self.assertEqual(unrelated.read_bytes(), b"unrelated fixture")
                self.assertTrue(unrelated.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY)
            finally:
                unrelated.chmod(stat.S_IWRITE)

    def test_requires_official_hosted_push_context_before_account_creation(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(fixture, "add_user") as add:
            with self.assertRaises(PermissionError), fixture.temporary_account():
                self.fail("An ordinary Windows machine must refuse account creation")
        add.assert_not_called()

    def test_failed_logon_removes_the_account_that_was_created(self):
        created = []

        def add(_, level, info, parameter):
            record = ctypes.cast(info, ctypes.POINTER(fixture.UserInfo)).contents
            self.assertEqual(level, 1)
            self.assertEqual(record.privilege, fixture.USER_PRIV_USER)
            created.append(record.name)
            return 0

        def reject(*_):
            ctypes.set_last_error(1326)
            return False

        with (patch.object(fixture, "require_hosted_fixture"), patch.object(fixture, "add_user", side_effect=add),
              patch.object(fixture, "logon", side_effect=reject),
              patch.object(fixture, "remove_user", return_value=0) as remove):
            with self.assertRaises(OSError) as exc, fixture.temporary_account():
                self.fail("An unsuccessful logon must not start a child")
        self.assertEqual(exc.exception.winerror, 1326)
        self.assertEqual(len(created), 1)
        remove.assert_called_once_with(None, created[0])

    def test_job_cleanup_terminates_descendants_and_waits_until_empty(self):
        counts = iter((2, 1, 0))

        def query(_, category, information, size, written):
            accounting = ctypes.cast(information, ctypes.POINTER(fixture.JobAccounting))
            accounting.contents.active_processes = next(counts)
            return True

        with (patch.object(fixture, "query_job", side_effect=query) as sampled,
              patch.object(fixture, "terminate_job", return_value=True) as terminate,
              patch.object(fixture.time, "sleep")):
            with fixture.dispose_job(17):
                pass
        self.assertEqual(sampled.call_count, 3)
        terminate.assert_called_once_with(17, 1)

    def test_job_cleanup_reports_timeout_when_descendants_remain(self):
        def query(_, category, information, size, written):
            accounting = ctypes.cast(information, ctypes.POINTER(fixture.JobAccounting))
            accounting.contents.active_processes = 1
            return True

        with (patch.object(fixture, "query_job", side_effect=query),
              patch.object(fixture, "terminate_job", return_value=True),
              patch.object(fixture.time, "monotonic", side_effect=[0, 6])):
            with self.assertRaisesRegex(TimeoutError, "remained active"), fixture.dispose_job(17):
                pass


if __name__ == "__main__":
    unittest.main()
