"""Exercise the shared archive code with synthetic profiles on Windows NTFS."""

from contextlib import nullcontext, redirect_stdout
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from codexp_cli import bridge, codexp, history, platform_paths, storage, windows_files as win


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

    def test_return_keeps_committed_binding_when_ntfs_retirement_runs_out_of_space(self):
        binding = self.directory / "binding.json"
        state = {"uuid": self.session, "thread_id": str(uuid4())}
        initial = [{"kind": "userMessage", "text": "first fictitious request"}]
        evidence = initial + [{"kind": "userMessage", "text": "second fictitious request"}]
        with history.locked(self.directory):
            previous = bridge.prepare(self.directory, state, binding, initial, (None, []), [], push=True)
        old_id = previous["receipt"]
        rename = win.rename_open_file
        failures = []

        def occupied_volume(handle, target, *, replace):
            if target == binding and old_id in json.loads(binding.read_bytes()).get("return_retired", []):
                failures.append(target)
                raise ctypes.WinError(112)  # ERROR_DISK_FULL
            return rename(handle, target, replace=replace)

        with history.locked(self.directory), patch.object(win, "rename_open_file", side_effect=occupied_volume):
            current = bridge.prepare(self.directory, state, binding, evidence, (None, []), [], push=True)
        self.assertEqual(failures, [binding])
        self.assertEqual(json.loads(binding.read_bytes()), state)
        self.assertEqual(state["return_retired"], [old_id])
        self.assertEqual(state["next_prompt_receipt"], current["receipt"])
        self.assertEqual(state["resume_receipt"], current["receipt"])
        self.assertNotIn("return_checkpoint", state)
        self.assertFalse((self.directory / f"{old_id}.return.json").exists())
        self.assertEqual(bridge.archived_packet(self.directory, self.session, old_id), previous)
        self.assertFalse(list(self.directory.glob(".state-*")))

        with history.locked(self.directory):
            reloaded = json.loads(binding.read_bytes())
            self.assertEqual(bridge.prepare(self.directory, reloaded, binding, evidence, (None, []), [],
                                            push=True), current)
            self.assertNotIn("return_retired", json.loads(binding.read_bytes()))
            self.assertEqual(len(list(self.directory.glob("*.return-delta.json"))), 2)
            self.assertTrue(bridge.acknowledge(reloaded, binding, current))
        confirmed = json.loads(binding.read_bytes())
        self.assertEqual(confirmed["return_checkpoint"]["last_receipt"], current["receipt"])
        self.assertNotIn("return_pending", confirmed)

    def test_return_chain_pins_the_ntfs_root_until_verification_finishes(self):
        thread = str(uuid4())
        state = {"uuid": self.session, "thread_id": thread}
        binding = self.directory / "binding.json"
        evidence = [{"kind": "userMessage", "text": "fictional recorded marker"}]
        first = bridge.prepare(self.directory, state, binding, evidence, (None, []), [], push=True)
        evidence = evidence + [{"kind": "userMessage", "text": "second fictional marker"}]
        older = bridge.prepare(self.directory, state, binding, evidence, (None, []), [], push=True)
        # Two one-record segments coalesce. A third record references that
        # two-record base, so the verified read must still span two files.
        evidence = evidence + [{"kind": "userMessage", "text": "third fictional marker"}]
        current = bridge.prepare(self.directory, state, binding, evidence, (None, []), [], push=True)
        self.assertIsNone(bridge.read_delta(self.directory, older["receipt"])["base"])
        self.assertEqual(bridge.read_delta(self.directory, current["receipt"])["base"], older["receipt"])
        self.assertEqual(bridge.archived_packet(self.directory, self.session, first["receipt"]), first)
        rename_destination = self.directory.with_name("Temporary rename target")
        read = bridge.read_windows_delta
        seen = []

        def observe(directory, receipt, *, parent):
            seen.append((receipt, parent))
            with self.assertRaises(PermissionError):
                directory.rename(rename_destination)
            return read(directory, receipt, parent=parent)

        with patch.object(bridge, "read_windows_delta", side_effect=observe):
            self.assertEqual(bridge.archived_packet(self.directory, self.session, current["receipt"]), current)
        self.assertEqual([receipt for receipt, _ in seen], [current["receipt"], older["receipt"]])
        self.assertEqual(seen[0][1], seen[1][1])
        self.directory.rename(rename_destination)
        rename_destination.rename(self.directory)

    def test_malformed_ntfs_delta_keeps_the_materialized_receipt(self):
        state = {"uuid": self.session, "thread_id": str(uuid4())}
        binding = self.directory / "binding.json"
        evidence = [{"kind": "userMessage", "text": "fictional recorded marker"}]
        packet = bridge.prepare(self.directory, state, binding, evidence, (None, []), [], push=True)
        receipt = packet["receipt"]
        segment = bridge.delta_path(self.directory, receipt)
        history.atomic_json(segment, [])
        saved = binding.read_bytes()
        with self.assertRaisesRegex(history.TransferError, "archived return segment is malformed"):
            bridge.archived_packet(self.directory, self.session, receipt)
        self.assertEqual(binding.read_bytes(), saved)
        self.assertEqual(segment.read_bytes().strip(), b"[]")
        self.assertEqual(bridge.packet(self.directory, self.session, receipt), packet)

    def test_return_delta_refuses_an_ntfs_hardlink_and_preserves_receipt(self):
        thread = str(uuid4())
        state = {"uuid": self.session, "thread_id": thread}
        binding = self.directory / "binding.json"
        evidence = [{"kind": "userMessage", "text": "fictional recorded marker"}]
        receipt = bridge.prepare(self.directory, state, binding, evidence, (None, []), [], push=True)
        segment = bridge.delta_path(self.directory, receipt["receipt"])
        self.assertEqual(bridge.archived_packet(self.directory, self.session, receipt["receipt"]), receipt)
        alias = self.directory / "linked segment.json"
        os.link(segment, alias)
        with self.assertRaises(ValueError):
            bridge.archived_packet(self.directory, self.session, receipt["receipt"])
        self.assertEqual(bridge.packet(self.directory, self.session, receipt["receipt"]), receipt)
        alias.unlink()
        self.assertEqual(bridge.archived_packet(self.directory, self.session, receipt["receipt"]), receipt)

    def test_incremental_sqlite_journal_has_private_ownership_before_commit(self):
        parent = self.append("fictional earlier decision")
        with history.locked(self.directory):
            history.ingest(self.source, self.archive, self.session, self.profile)
        self.append("fictional appended decision", parent=parent)
        journal = self.archive.with_name(self.archive.name + "-journal")
        persist = history.save_report

        def check_journal(db, report, progress, exists):
            self.assertTrue(exists)
            with win.private_file(journal):
                self.assertGreater(journal.stat().st_size, 0)
            persist(db, report, progress, exists)

        with history.locked(self.directory), patch.object(history, "save_report", side_effect=check_journal) as checked:
            history.ingest(self.source, self.archive, self.session, self.profile)
        checked.assert_called_once()
        self.assertFalse(journal.exists())
        self.assertEqual(self.read_rows(), ["fictional earlier decision", "fictional appended decision"])

    def test_incremental_sqlite_refuses_a_linked_journal_without_replacing_it(self):
        parent = self.append("fictional earlier decision")
        with history.locked(self.directory):
            history.ingest(self.source, self.archive, self.session, self.profile)
        self.append("fictional appended decision", parent=parent)
        before = self.archive.read_bytes()
        other = self.directory / "synthetic empty entry"
        journal = self.archive.with_name(self.archive.name + "-journal")
        win.new_private_file(other)
        os.link(other, journal)

        with history.locked(self.directory), self.assertRaisesRegex(ValueError, "hard link"):
            history.ingest(self.source, self.archive, self.session, self.profile)
        self.assertEqual(self.archive.read_bytes(), before)
        self.assertTrue(journal.samefile(other))
        self.assertEqual(other.read_bytes(), b"")

    def test_unfiltered_history_page_preserves_the_archive_and_read_order(self):
        parent = None
        for number in range(1, 7):
            parent = self.append(f"fictional history record {number}", parent=parent)
        with history.locked(self.directory):
            history.ingest(self.source, self.archive, self.session, self.profile)
        before = self.archive.read_bytes()
        settings = SimpleNamespace(text=[], words=[], file=None, all_branches=False, prior_context=False,
                                   reverse=True, rank=False, start=2, to=5, id=None, limit=1, skip=1,
                                   budget=2000, any_term=False, offset=None, around=0)
        with storage.archive_reader(self.directory), history.read_archive(self.archive) as database:
            page = list(history.history_rows(database, start=2, end=5, reverse=True, page=(2, 1)))
            self.assertEqual([tuple(row) for row in page], [(4,), (3,)])
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(codexp.print_history(database, settings), 0)
        self.assertIn("fictional history record 4", output.getvalue())
        self.assertNotIn("fictional history record 5", output.getvalue())
        self.assertNotIn("fictional history record 3", output.getvalue())
        self.assertIn("--skip 2", output.getvalue())
        self.assertEqual(self.archive.read_bytes(), before)

    def test_distinct_ntfs_profiles_with_the_same_uuid_keep_separate_archives(self):
        state = history.private_dir(self.profile.parent / "State")
        history.private_dir(state / "profiles")
        left, right = (history.private_dir(self.profile.parent / name) for name in ("K", "k"))
        # pathlib folds these names even though NTFS gives them separate IDs.
        self.assertEqual(left, right)
        self.assertFalse(platform_paths.same_profile(left, right))
        left_state, right_state = (history.private_dir(platform_paths.profile_state(state, profile))
                                   for profile in (left, right))
        self.assertNotEqual(left_state, right_state)
        sources = []
        for profile, marker in ((left, "fictional left"), (right, "fictional right")):
            projects = history.private_dir(profile / "projects")
            directory = history.private_dir(projects / "fictional")
            self.source = directory / f"{self.session}.jsonl"
            self.append(marker)
            sources.append(self.source)
        with patch.object(win, "binary_stream", wraps=win.binary_stream) as stream:
            with self.assertRaisesRegex(history.TransferError, "selected Claude profile"):
                history.validate_source(sources[1], self.session, left / "projects")
            stream.assert_not_called()
        for profile, directory, source, expected in zip((left, right), (left_state, right_state), sources,
                                                        ("fictional left", "fictional right"), strict=True):
            self.directory = directory
            self.archive = directory / "history.sqlite3"
            with history.locked(directory):
                history.ingest(source, self.archive, self.session, profile)
            self.assertEqual(self.read_rows(), [expected])

    def test_ascii_profile_alias_uses_the_same_state_and_legacy_state_is_preserved(self):
        root = history.private_dir(self.profile.parent / "State")
        profiles = history.private_dir(root / "profiles")
        alias = self.profile.with_name(self.profile.name.upper())
        self.assertTrue(platform_paths.same_profile(self.profile, alias))
        self.assertEqual(platform_paths.profile_state(root, self.profile), platform_paths.profile_state(root, alias))
        previous = hashlib.sha256(os.fsencode(os.path.normcase(self.profile))).hexdigest()[:32]
        old = history.private_dir(profiles / previous)
        marker = old / "fixture-kept"
        win.atomic_write(marker, b"preserve experimental state")
        with self.assertRaisesRegex(ValueError, "Experimental Windows profile state"):
            platform_paths.profile_state(root, self.profile)
        self.assertEqual(marker.read_bytes(), b"preserve experimental state")
        self.assertEqual(list(profiles.iterdir()), [old])

    def test_configured_profile_replacement_is_rejected_before_source_read(self):
        chosen = platform_paths.windows_profile_identity(self.profile)
        self.profile.rename(self.profile.with_name("Previous isolated profile"))
        history.private_dir(self.profile)
        self.assertNotEqual(platform_paths.windows_profile_identity(self.profile), chosen)
        alias = self.profile.with_name(self.profile.name.upper())
        with (patch.object(history, "PROFILE", self.profile),
              patch.object(history, "PROFILE_IDENTITY", chosen),
              patch.object(history, "require_profile", return_value=alias),
              patch.object(win, "source_stream") as source):
            with self.assertRaisesRegex(history.TransferError, "profile changed"):
                with history.source_file(self.source, self.session, alias):
                    self.fail("unexpected transcript read")
            source.assert_not_called()

    def test_existing_link_prepares_return_with_an_ascii_profile_alias(self):
        self.append("fictional Claude decision")
        codex_home = self.profile.parent / "Codex fixture"
        thread = str(uuid4())
        alias = self.profile.with_name(self.profile.name.upper())
        state = history.private_dir(history.private_dir(self.directory / "sessions") / self.session)
        binding = state / "binding.json"
        history.atomic_json(binding, {"uuid": self.session, "thread_id": thread, "profile_id": self.directory.name,
                                      "origin_profile": str(alias), "claude_command": "claude"})

        class FixtureServer:
            def request(self, method, params):
                if method == "thread/read":
                    return {"thread": {"id": thread, "status": {"type": "idle"}}}
                if method == "thread/turns/list":
                    return {"data": [{"id": "test-turn", "status": "completed", "items": [
                        {"id": "test-item", "type": "agentMessage", "text": "fictional change"},
                    ]}]}
                raise AssertionError("Unexpected fixture request")

        with (patch.object(history, "PROFILE", self.profile),
              patch.object(history, "PROFILE_IDENTITY", platform_paths.windows_profile_identity(self.profile)),
              patch.object(history, "ROOT", self.directory),
              patch.object(codexp, "codex_executable", return_value="fixture-codex"),
              patch.object(codexp, "linked_codex_home", return_value=codex_home),
              patch.object(codexp, "AppServer", return_value=nullcontext(FixtureServer()))):
            result = codexp.prepare_return(thread, None, hook_turn="fixture-hook", source_id=self.session)
        self.assertTrue(result["available"])
        self.assertEqual(result["command"], f"claude --resume {self.session}")
        self.assertEqual(result["record_count"], 1)
        self.assertEqual(json.loads(binding.read_bytes())["next_prompt_receipt"], result["receipt_id"])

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
