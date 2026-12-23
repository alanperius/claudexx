"""Synthetic, independent decisions and explicit corrections across compactions."""
import json
import sqlite3
import unittest

from codexp_cli import continuity as c


class Intent(unittest.TestCase):
    def test_decisions_are_not_keywords(self):
        for preference, example, proposal, replacement in (
            ("I prefer PostgreSQL.", "For a fictional test, use MySQL.", "I suggest MySQL.",
             "Let's drop PostgreSQL and use MySQL."),
            ("Eu prefiro PostgreSQL.", "Num teste fictício, use MySQL.", "Sugiro MySQL.",
             "Vamos abandonar PostgreSQL e utilizar MySQL."),
        ):
            with self.subTest(preference=preference):
                state = c.Index("claude")
                state.observe(1, "user", preference)
                state.observe(2, "user", example)
                self.assertEqual(state.entries["preference"], [1])
                self.assertEqual(state.entries["example_or_quote"], [2])
                state.observe(3, "assistant", proposal)
                state.observe(4, "assistant", replacement)
                state.observe(5, "user", "> " + replacement)
                state.observe(6, "summary", replacement)
                self.assertNotIn("confirmed", state.entries)
                self.assertEqual(state.entries["proposal"], [3])
                state.observe(7, "user", replacement)
                refs = state.packet()["refs"]
                self.assertEqual(refs["confirmed"], [7])
                self.assertEqual(refs["superseded"], [1])
                self.assertNotIn("preference", refs)
                self.assertEqual(refs["original"], [1])
                self.assertNotIn("current", refs)
                self.assertNotIn("MySQL", state.render(1024))

    def test_repeated_confirmation_and_preference_are_both_replaced(self):
        state = c.Index("claude")
        for i, text in enumerate(("Decision: use PostgreSQL.", "Decision: use PostgreSQL.",
                                  "I prefer PostgreSQL.", "Replace PostgreSQL with MySQL."), 1):
            state.observe(i, "user", text)
        self.assertEqual(state.entries["confirmed"], [4])
        self.assertEqual(state.entries["superseded"], [1, 2, 3])
        self.assertFalse(state.entries["preference"])

    def test_uncertainty(self):
        for text in ("Should we replace PostgreSQL with MySQL?", "Let's drop PostgreSQL and use MySQL if approved.",
                     "Decisão: usar Redis?","Decision: use MySQL\nonly for examples",
                     "Example: Decision: use MySQL", '"Decision: use PostgreSQL."',
                     "Se der, decidimos usar MongoDB.", "I prefer MongoDB, for tests only."):
            with self.subTest(text=text):
                self.assertIsNone(c.interpret("user", text)[1])

    def test_only_selected_rows_and_never_sidebranches(self):
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        db.execute("CREATE TABLE records(seq INTEGER PRIMARY KEY,role,lane,body)")
        for n, role, lane, text in (
            (1, "user", "before_compaction", "Decision: use PostgreSQL."),
            (2, "user", "other", "Decision: use SQLite."),
            (3, "summary", "active", "Decision: use MongoDB."),
            (4, "user", "active", "Replace PostgreSQL with MySQL."),
            (5, "user", "active", "Decision: use Redis."),
        ):
            data = json.dumps({"blocks": [{"kind": "text", "text": text}]})
            db.execute("INSERT INTO records VALUES (?,?,?,?)", (n, role, lane, data))
        index = c.from_archive(db, [4, 3, 1, 4, 2])
        self.assertEqual(index.entries["confirmed"], [4])
        self.assertEqual(index.entries["superseded"], [1])
        self.assertEqual(index.entries["compaction"], [3])
        self.assertTrue(index.render(512))
        for n in (0, 40, 100, 140, 180, 256, 512):
            self.assertLessEqual(len(index.render(n).encode()), n)

    def test_no_resurrected_decisions_or_lost_goal(self):
        state = c.Index("claude")
        state.observe(1, "user", "Goal: preserve the session.")
        state.observe(2, "user", "Decision: use PostgreSQL.")
        for n in range(3, 12):
            state.observe(n, "user", "I prefer PostgreSQL.")
        state.observe(12, "user", "Replace PostgreSQL with MySQL.")
        state.observe(13, "user", "Constraint: keep wire v2.")
        self.assertEqual(state.entries["current"], [1])
        self.assertEqual(state.entries["confirmed"], [12])
        self.assertNotIn("preference", state.packet()["refs"])
        receipt = [dict(kind="userMessage", text="Decision: use PostgreSQL."),
                   dict(kind="userMessage", text="Replace PostgreSQL with MySQL.")] + [
            dict(kind="agentMessage", text="historical") for _ in range(256)]
        self.assertEqual(c.from_receipt(receipt[:256]).entries["confirmed"], [2])
        for length in (257, 258):
            index = c.from_receipt(receipt[:length])
            self.assertIn("partial", index.entries)
            self.assertNotIn(1, index.entries.get("confirmed", []))
            self.assertNotIn("original", index.entries)

    def test_receipt_offsets_and_provenance(self):
        index = c.from_receipt([
            dict(kind="commandExecution", observed_exit_code=1),
            dict(kind="userMessage", text="Decision: use Redis"),
            dict(kind="agentMessage", text="Replace Redis with SQLite"),
            dict(kind="contextCompaction"),
            dict(kind="fileChange", observed_status="completed"),
        ], offset=10)
        self.assertEqual(index.entries["confirmed"], [12])
        self.assertEqual(index.entries["failure"], [11])
        self.assertEqual(index.entries["compaction"], [14])
        self.assertEqual(index.entries["changed_files"], [15])
        self.assertNotIn("superseded", index.entries)
