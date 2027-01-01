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
        db.execute("CREATE TABLE records(seq INTEGER PRIMARY KEY,role,lane,body,cwd,branch)")
        for n, role, lane, text in (
            (1, "user", "before_compaction", "Decision: use PostgreSQL."),
            (2, "user", "other", "Decision: use SQLite."),
            (3, "summary", "active", "Decision: use MongoDB."),
            (4, "user", "active", "Replace PostgreSQL with MySQL."),
            (5, "user", "active", "Decision: use Redis."),
        ):
            data = json.dumps({"blocks": [{"kind": "text", "text": text}]})
            db.execute("INSERT INTO records VALUES (?,?,?,?,NULL,NULL)", (n, role, lane, data))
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

    def test_old_placeholder_refs_are_rechecked_from_evidence_in_both_directions(self):
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        db.execute("CREATE TABLE records(seq INTEGER PRIMARY KEY,role,lane,body,cwd,branch)")
        records = []
        for n, statement in enumerate(("Decision: use Oak.", "Replace Oak with T.B.D.",
                                       "Decisão: usar indefinido.", "Replace Oak with Maple."), 1):
            body = json.dumps({"blocks": [{"kind": "text", "text": statement}]})
            db.execute("INSERT INTO records VALUES (?,?,?,?,NULL,NULL)", (n, "user", "active", body))
            records.append(dict(kind="userMessage", text=statement))
            archive = c.from_archive(db, range(1, n + 1)).packet()
            receipt = c.from_receipt(records).packet()
            self.assertEqual(archive["refs"], receipt["refs"])
            self.assertEqual(archive["version"], 1)
            self.assertEqual(archive["refs"]["confirmed"], [1] if n < 4 else [4])
            self.assertEqual(archive["refs"].get("superseded", []), [] if n < 4 else [1])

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


class TaskBoundaries(unittest.TestCase):
    def archive(self, texts, selected=None, *, metadata_only=False):
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        db.execute("CREATE TABLE records(seq INTEGER PRIMARY KEY,role,lane,body,cwd,branch)")
        for n, text in enumerate(texts, 1):
            role, lane, value = text if isinstance(text, tuple) else ("user", "active", text)
            body = json.dumps({"blocks": [{"kind": "text", "text": value}]})
            db.execute("INSERT INTO records VALUES (?,?,?,?,NULL,NULL)", (n, role, lane, body))
        class MetadataOnly:
            execute = db.execute

        source = MetadataOnly() if metadata_only else db
        return c.from_archive(source, selected or range(1, len(texts) + 1)).packet()["refs"]

    def both(self, texts):
        rows = [dict(kind="userMessage", text=t) for t in texts]
        refs = c.from_receipt(rows).packet()["refs"]
        self.assertEqual(self.archive(texts), refs)
        return refs

    def test_scope_switch_withholds_stale_current_until_an_explicit_goal(self):
        for heading in ("Project: Meadow", "Projeto: Prado", "Task B: change.", "Outra tarefa: mapa."):
            rows = ["Goal: design a kite.", "Decision: use Ash.", heading, "Decision: use Pine.", "ok"]
            for refs in (self.both(rows), self.archive(rows, (1, 2, 4, 5))):
                self.assertEqual(refs["goal"], [1])
                self.assertEqual(refs["confirmed"], [2, 4])
                self.assertNotIn("current", refs)
            self.assertEqual([6], self.both(rows + ["Objetivo: desenhar o mapa."])["current"])
        self.assertNotIn("current", self.both(["ok", "Constraint: stay offline."]))
        self.assertEqual([1], self.both(["Goal: design.", "> Project: a quote."])["current"])

    def test_an_omitted_trailing_heading_vetoes_a_stale_goal(self):
        with sqlite3.connect(":memory:") as db:
            self.addCleanup(db.close)
            db.row_factory = sqlite3.Row
            db.execute("CREATE TABLE records(seq INTEGER PRIMARY KEY,role,lane,body,cwd,branch)")
            for n, value in enumerate(("Goal: maps.", "Projeto: Sol"), 1):
                body = json.dumps({"blocks": [{"kind": "text", "text": value}]})
                db.execute("INSERT INTO records VALUES (?,?,?,?,NULL,NULL)", (n, "user", "active", body))
            refs = c.from_archive(db, [1], through=2).packet()["refs"]
            self.assertEqual(refs, {"original": [1], "goal": [1]})

    def test_change_only_replaces_the_choice_in_the_same_task(self):
        for heading, new, pick, change in (
                ("Task: charts.", "Task: cards.", "Decision: use Ash.", "Replace Ash with Pine."),
                ("Project: print.", "Other task: toolbar.", "I prefer Ink.", "Replace Ink with Clay."),
                ("Objetivo: desenhar ícones.", "Objetivo: criar menu.", "Decidimos usar Cedro.",
                 "Vamos abandonar Cedro e usar Lua."),
                ("Projeto A: exportação.", "Tarefa B: busca.", "Prefiro Giz.", "Vamos abandonar Giz e usar Lume.")):
            with self.subTest(heading=heading):
                label = c.interpret("user", pick)[0]
                for repeat in (False, True):
                    texts = [heading, pick, new] + ([pick] if repeat else []) + [change]
                    refs = self.both(texts)
                    self.assertIn(2, refs[label])
                    self.assertIn(len(texts), refs["confirmed"])
                    self.assertEqual([4] if repeat else [], refs.get("superseded", []))

    def test_assistant_topic_and_quoted_task_do_not_replace_the_users_scope(self):
        state = c.Index("claude")
        for n, (role, text) in enumerate((
                ("user", "Task: calendar."), ("user", "Decision: use Sky."),
                ("assistant", "Goal: change the invoice."), ("summary", "Tarefa: alterar o menu."),
                ("user", "Example: Goal: another feature."), ("user", "> Project: unrelated."),
                ("user", "Project tests passed."), ("user", "Tarefa continua pendente."),
                ("user", "Replace Sky with Sand.")), 1):
            state.observe(n, role, text)
        self.assertEqual([9], state.entries["confirmed"])
        self.assertEqual([2], state.entries["superseded"])

    def test_unselected_task_can_only_veto_a_cross_task_match(self):
        for hidden in ("Different task: portraits.", "## Projeto: Fazenda.", "Nova tarefa: menu.",
                       "Back to the project calendar.", "Voltando ao projeto Cacto.",
                       " " * 1024 + "Goal: new brush.", "Task: benches.\nExample: a sample screen.",
                       " " * 1024 + "Tarefa: paleta.\nExemplo: tinta."):
            rows = ["Decision: use Ash.", hidden, "Decision: use Ash.", "Replace Ash with Pine."]
            self.assertEqual(self.both(rows)["superseded"], [3])
            refs = self.archive(rows, (4, 1, 3))
            previous = ({"confirmed": [1, 4]} if hasattr(sqlite3.Connection, "blobopen")
                        else {"confirmed": [4], "uncertain": [1]})
            self.assertEqual(refs, {"original": [1], "superseded": [3], **previous})
            self.assertNotIn(2, [n for group in refs.values() for n in group])
        for ignored in (("user", "other", "Goal: another task."), ("tool", "active", "Task: vouchers."),
                        ("summary", "active", "Task: stamps."), "Example: Goal: cards.",
                        "Decisão: usar Omitido.", "Checking the spelling."):
            refs = self.archive(["I prefer Ink.", ignored, "Replace Ink with Clay."], (1, 3))
            opaque = isinstance(ignored, str) and not hasattr(sqlite3.Connection, "blobopen")
            self.assertEqual(refs, {"original": [1], "confirmed": [3],
                                    ("uncertain" if opaque else "superseded"): [1]})

    def test_unknown_scope_only_affects_the_link_across_that_gap(self):
        rows = ["Decision: use Oak.", "Task: other.", "Decision: use Oak.", "Replace Oak with Clay."]
        self.assertEqual(self.archive(rows, [1, 3, 4], metadata_only=True),
                         {"original": [1], "confirmed": [4], "uncertain": [1], "superseded": [3]})
        self.assertEqual(self.archive(rows, metadata_only=True)["confirmed"], [1, 4])
        rows[1] = ("tool", "active", "Task: simulated.")
        self.assertEqual([1, 3], self.archive(rows, [1, 3, 4], metadata_only=True)["superseded"])

    def test_checking_unselected_rows_is_bounded_per_archive_index(self):
        start, end = "Decision: use Rain.", "Replace Rain with Snow."
        overhead = len(json.dumps({"blocks": [{"kind": "text", "text": ""}]}).encode())
        for count, width, linked in ((16, 1, True), (17, 1, False), (2, 8192 - overhead, True),
                                     (2, 8193 - overhead, False)):
            texts = [start] + ["x" * width] * count + [end]
            refs = self.archive(texts, [1, len(texts)])
            linked = linked and hasattr(sqlite3.Connection, "blobopen")
            self.assertEqual(refs.get("superseded", []), [1] if linked else [])
            self.assertEqual(refs.get("uncertain", []), [] if linked else [1])
            self.assertEqual(refs["confirmed"], [len(texts)])
        rows = [start] + ["ok"] * 16 + [end, "ok", "Replace Snow with Sun."]
        refs = self.archive(rows, (1, 18, 20))
        if hasattr(sqlite3.Connection, "blobopen"):
            self.assertEqual([1], refs["superseded"])
            self.assertEqual([18], refs["uncertain"])
        else:
            self.assertNotIn("superseded", refs)
            self.assertEqual([1, 18], refs["uncertain"])
        self.assertEqual([20], refs["confirmed"])
        agent = ("assistant", "active", "next")
        far = self.archive([start] + [agent] * 2049 + [end], [1, 2051])
        self.assertEqual([2051], far["confirmed"])
        self.assertEqual([1], far["uncertain"])
        self.assertNotIn("superseded", far)
