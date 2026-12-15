"""Exercise the shared archive code with synthetic profiles on Windows NTFS."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from codexp_cli import history, storage, windows_files as win


class NativeWindowsArchive(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="claudexx-archive-")
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name).resolve()
        self.profile = folder / "Isolated profile"
        project = self.profile / "projects" / "fictional"
        with win.private_root(self.profile, create=True):
            pass
        history.private_dir(self.profile / "projects")
        history.private_dir(project)
        self.session = str(uuid4())
        self.source = project / f"{self.session}.jsonl"
        self.directory = history.private_dir(folder / "Private archive résumé")
        self.archive = self.directory / "history.sqlite3"

    def append(self, text, *, parent=None):
        key = str(uuid4())
        record = {"type": "user", "uuid": key, "sessionId": self.session,
                  "cwd": str(self.source.parent), "message": {"role": "user", "content": text}}
        if parent:
            record["parentUuid"] = parent
        if not self.source.exists():
            win.new_private_file(self.source)
        with self.source.open("ab") as file:
            file.write(json.dumps(record).encode("ascii") + b"\n")
        return key

    def read_rows(self):
        with storage.archive_reader(self.directory), history.read_archive(self.archive) as database:
            return [history.row_text(row) for row in database.execute("SELECT * FROM records ORDER BY seq")]

    def test_initial_import_append_reopen_and_reject_rewrite(self):
        prior = self.append("fictional marker one")
        with history.locked(self.directory):
            initial = history.ingest(self.source, self.archive, self.session, self.profile)
        with win.private_file(self.archive):
            self.assertEqual(self.read_rows(), ["fictional marker one"])
        self.assertEqual(initial["checkpoint"], self.source.stat().st_size)
        self.append("fictional marker two", parent=prior)
        with history.locked(self.directory):
            updated = history.ingest(self.source, self.archive, self.session, self.profile)
            self.assertEqual(history.ingest(self.source, self.archive, self.session, self.profile), updated)
        self.assertEqual(self.read_rows(), ["fictional marker one", "fictional marker two"])
        self.source.write_bytes(self.source.read_bytes().replace(b"marker one", b"marker BAD"))
        with history.locked(self.directory), self.assertRaises(history.TransferError):
            history.ingest(self.source, self.archive, self.session, self.profile)
        self.assertEqual(self.read_rows(), ["fictional marker one", "fictional marker two"])
        self.assertFalse(list(self.directory.glob(".archive-*")))


    def test_cleanup_preview_preserves_orphans_without_a_confirmation_token(self):
        root = history.private_dir(self.directory / "State")
        self.directory = history.private_dir(history.private_dir(root / "sessions") / self.session)
        self.archive = self.directory / "history.sqlite3"
        self.append("fictional archive eligible only for preview")
        with history.locked(self.directory):
            history.ingest(self.source, self.archive, self.session, self.profile)
        with patch.object(history, "ROOT", root), patch.object(history, "PROFILE", self.profile):
            self.assertEqual(storage.plan(self.session, None), ([], [self.session]))
            before = self.archive.read_bytes()
            self.source.unlink()
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(storage.cleanup(["--session", self.session, "--preview"]), 0)
            self.assertIn(self.session, output.getvalue())
            self.assertIn("preview-only", output.getvalue())
            self.assertNotIn("Confirmation token", output.getvalue())
            with self.assertRaisesRegex(history.TransferError, "preview-only"):
                storage.cleanup(["--session", self.session, "--confirm", "previously-generated-token"])
            self.assertEqual(self.archive.read_bytes(), before)
            self.assertFalse(list(root.glob(".cleanup-*")))


if __name__ == "__main__":
    unittest.main()
