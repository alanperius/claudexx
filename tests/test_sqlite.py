"""Integration tests of the production archive and recovery with disposable databases."""

import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import uuid

from bench_memory import append_fixture, SID
from codexp_cli import codexp, delivery, history
from test_overnight import row, line


class SQLiteTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="codexp-sqlite-accept-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.profile = self.root / "isolated"
        project = self.profile / "projects" / "-parent"
        project.mkdir(parents=True)
        self.uuid = SID
        self.source = project / f"{self.uuid}.jsonl"
        self.state = self.root / "state"
        self.state.mkdir(mode=0o700)
        self.session = history.private_dir(history.private_dir(self.state / "sessions") / self.uuid)
        self.archive = self.session / "history.sqlite3"
        self.receipt = self.session / "binding.json"
        self.thread = str(uuid.uuid4())

    def archive_rows(self):
        with history.read_archive(self.archive) as db:
            return [(row["message_id"], row["lane"], row["digest"])
                    for row in db.execute("SELECT message_id,lane,digest FROM records ORDER BY seq")]

    def ingest(self):
        return history.ingest(self.source, self.archive, self.uuid, self.profile)

    def test_refuses_linked_archive_before_opening_either_profile_copy(self):
        self.source.write_bytes(line(row(self.uuid, "original", "user", "Original fixture.")))
        initial = self.ingest()
        sibling = history.private_dir(self.state / "second-profile") / self.archive.name
        sibling.hardlink_to(self.archive)
        archive_bytes = self.archive.read_bytes()
        with self.source.open("ab") as stream:
            stream.write(line(row(self.uuid, "extra", "user", "Only the first profile should see this.", "original")))
        with self.assertRaisesRegex(history.TransferError, "more than one filesystem link"):
            self.ingest()
        with self.assertRaisesRegex(history.TransferError, "more than one filesystem link"):
            history.archive_report(sibling, self.uuid)
        self.assertEqual(self.archive.read_bytes(), archive_bytes)
        self.assertEqual(sibling.read_bytes(), archive_bytes)
        sibling.unlink()
        self.assertEqual(self.ingest()["preserved"], initial["preserved"] + 1)

    def test_refuses_linked_sqlite_sidecars_before_opening_database(self):
        self.source.write_bytes(line(row(self.uuid, "original", "user", "Original fixture.")))
        self.ingest()
        archive_bytes = self.archive.read_bytes()
        other = self.root / "unrelated-fixture"
        other.touch(mode=0o600)
        for suffix in ("-journal", "-wal", "-shm"):
            with self.subTest(suffix=suffix):
                sidecar = self.archive.with_name(self.archive.name + suffix)
                sidecar.hardlink_to(other)
                with patch.object(sqlite3, "connect", side_effect=AssertionError("unexpected SQLite open")):
                    with self.assertRaisesRegex(history.TransferError, "more than one filesystem link"):
                        history.archive_report(self.archive, self.uuid)
                self.assertEqual(self.archive.read_bytes(), archive_bytes)
                self.assertEqual(other.read_bytes(), b"")
                sidecar.unlink()

    def test_publishing_rechecks_consumed_bytes_when_timestamps_do_not_change(self):
        opening = line(row(self.uuid, "original", "user", "Keep this fictional requirement."))
        tail = line(row(self.uuid, "next", "assistant", "Fictional marker A.", "original"))
        fstat = os.fstat
        parse = history.parse_source
        check_source = history.stable_source

        for incremental in (False, True):
            with self.subTest(incremental=incremental):
                archive = self.session / ("incremental.sqlite3" if incremental else "initial.sqlite3")
                self.source.write_bytes(opening)
                if incremental:
                    before = history.ingest(self.source, archive, self.uuid, self.profile)
                with self.source.open("ab") as stream:
                    stream.write(tail)
                original = self.source.stat()

                def rewrite_after_parse(*args, **kwargs):
                    report = parse(*args, **kwargs)
                    with self.source.open("r+b") as stream:
                        stream.seek(len(opening))
                        stream.write(tail.replace(b"marker A", b"marker B"))
                    os.utime(self.source, ns=(original.st_atime_ns, original.st_mtime_ns))
                    return report

                def same_clock_tick(descriptor):
                    observed = fstat(descriptor)
                    if os.path.samestat(observed, original):
                        return SimpleNamespace(st_size=observed.st_size, st_mtime_ns=observed.st_mtime_ns,
                                               st_ctime_ns=original.st_ctime_ns)
                    return observed

                def verify(*args, **kwargs):
                    with patch.object(history.os, "fstat", side_effect=same_clock_tick):
                        return check_source(*args, **kwargs)

                with (patch.object(history, "parse_source", side_effect=rewrite_after_parse),
                      patch.object(history, "stable_source", side_effect=verify),
                      self.assertRaisesRegex(history.TransferError, "transcript changed")):
                    history.ingest(self.source, archive, self.uuid, self.profile)
                if incremental:
                    self.assertEqual(history.archive_report(archive, self.uuid), before)
                else:
                    self.assertFalse(archive.exists())
                updated = history.ingest(self.source, archive, self.uuid, self.profile)
                self.assertEqual(updated["checkpoint"], self.source.stat().st_size)
                with history.read_archive(archive) as database:
                    bodies = [history.row_text(record) for record in database.execute("SELECT * FROM records ORDER BY seq")]
                self.assertEqual(bodies, ["Keep this fictional requirement.", "Fictional marker B."])

    def test_incomplete_ancestry_never_relabels_or_releases_inactive_markers(self):
        start = row(self.uuid, "one", "user", "A historical checkpoint.")
        self.source.write_bytes(line(start))
        self.ingest()
        with history.read_archive(self.archive) as db:
            digest = history.markers(db)[1]
        with self.source.open("ab") as out:
            out.write(line(row(self.uuid, "loop", "system", subtype="compact_boundary",
                               logicalParentUuid="two")))
            out.write(line(row(self.uuid, "two", "user", "A newer checkpoint.", "loop")))
        report = self.ingest()
        self.assertFalse(report["graph_complete"])
        with history.read_archive(self.archive) as db:
            for field in ("delivered", "uncertain_markers"):
                with self.assertRaisesRegex(codexp.bridge.HistoryDiverged, "Could not verify the conversation path"):
                    codexp.verify_delivered(db, {field: {"1": digest}}, report)
                for broken in ({"1": "0" * 64}, {"1": digest, "29": digest}):
                    with self.assertRaisesRegex(history.TransferError, "tracked excerpts") as error:
                        codexp.verify_delivered(db, {field: broken}, report)
                    self.assertNotIsInstance(error.exception, codexp.bridge.HistoryDiverged)
            self.assertNotIn(1, history.markers(db))

    def test_sync_display_is_directional_and_never_echoes_arbitrary_link_text(self):
        sync = {"direction": "codex-to-claude", "at": "2026-03-05T07:09:10+00:00"}
        self.assertEqual(delivery.sync_label({"last_sync": sync}), "Codex → Claude, 2026-03-05 07:09:10 UTC")
        for value in (None, {}, [], "invalid", dict(sync, direction="fake"), dict(sync, at="private"),
                      dict(sync, at="2026-03-05T07:09:10-03:00"), dict(sync, at="2026-03-05\n07:09:10+00:00")):
            self.assertEqual(delivery.sync_label({"last_sync": value}), "Unknown")

    def test_append_across_two_compaction_boundaries_matches_full_archive(self):
        events = [row(self.uuid, "one", "user", "Origin before both compact boundaries"),
                  row(self.uuid, "two", "assistant", "Discard the unstable variant", "one")]
        self.source.write_bytes(b"".join(map(line, events)))
        before = self.ingest()
        with self.source.open("ab") as out:
            out.write(line(row(self.uuid, "c1", "system", None, subtype="compact_boundary", logicalParentUuid="two")))
            out.write(line(row(self.uuid, "three", "user", "Keep ordered fixture.", "c1")))
        self.assertGreater(self.ingest()["preserved"], before["preserved"])
        with self.source.open("ab") as out:
            out.write(line(row(self.uuid, "c2", "system", None, subtype="compact_boundary", logicalParentUuid="three")))
            out.write(line(row(self.uuid, "four", "assistant", "Final fixture confirmation.", "c2")))
        self.ingest()
        rows = self.archive_rows()
        fresh = self.session / "full.sqlite3"
        history.ingest(self.source, fresh, self.uuid, self.profile)
        with history.read_archive(fresh) as db:
            fresh_rows = [tuple(record) for record in db.execute(
                "SELECT message_id,lane,digest FROM records ORDER BY seq")]
        self.assertEqual(rows, fresh_rows)
        self.assertEqual([entry[1] for entry in rows],
                         ["before_compaction"] * 5 + ["active"])

    def test_recover_uncertain_without_claiming_delivery_or_reinjecting(self):
        self.source.write_bytes(line(row(self.uuid, "first", "user", "Record for an uncertain fixture")))
        report = self.ingest()
        with history.read_archive(self.archive) as db:
            markers = history.markers(db, [1])
        plan = delivery.make_plan(report, self.thread, markers, 2, None, "synthetic-payload")
        history.atomic_json(self.receipt, {"uuid": self.uuid, "thread_id": self.thread,
                                          "pending_injection": plan, "injected": [], "delivered": {}})
        args = SimpleNamespace(resume_codex=self.thread, from_claude=None, preview=True, lock_wait=0)
        with (patch.object(history, "ROOT", self.state), patch.object(codexp, "AppServer") as native,
              contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(codexp.recover_injection(args), 0)
            self.assertIn("pending_injection", json.loads(self.receipt.read_text()))
            args.preview = False
            self.assertEqual(codexp.recover_injection(args), 0)
            self.assertEqual(codexp.recover_injection(args), 0)
            actual = codexp.load_binding(self.receipt, self.uuid, self.thread)
            native.assert_not_called()
        self.assertEqual(actual["delivered"], {})
        self.assertEqual(actual["uncertain_markers"], {"1": markers[1]})
        self.assertEqual(self.ingest()["preserved"], 1)

    def test_process_crash_during_real_increment_preserves_previous_revision(self):
        size, leaf = append_fixture(self.source, 1_000_000)
        original = self.ingest()
        append_fixture(self.source, 13_000_000, size, leaf)
        code = """
import os, sys
from pathlib import Path
from codexp_cli import history
source, archive, profile = map(Path, sys.argv[1:])
def under_test(*_args, **_kwargs):
    os._exit(79)
history.save_report = under_test
history.ingest(source, archive, source.stem, profile)
"""
        result = subprocess.run([sys.executable, "-B", "-c", code, self.source, self.archive, self.profile],
                                timeout=12, capture_output=True)
        self.assertEqual(result.returncode, 79, result.stderr.decode())
        # SQLite may have left a hot journal. The writable ingest entry point
        # can recover the committed state, then apply the append exactly once.
        newest = self.ingest()
        self.assertGreater(newest["preserved"], original["preserved"])
        self.assertEqual(self.ingest(), newest)
        with history.read_archive(self.archive) as db:
            self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("SELECT count(*) FROM records").fetchone()[0], newest["preserved"])


if __name__ == "__main__":
    unittest.main()
