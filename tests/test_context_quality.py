"""Exercise the same selection and evidence checks on both archive adapters."""
import json
from pathlib import Path
from unittest.mock import patch
import tempfile
import unicodedata
import unittest
import uuid

import bench_continuity as bench
from codexp_cli import history, selection
from test_overnight import converted


class Quality(unittest.TestCase):
    def sample(self, case, limit=bench.LIMIT):
        sid = str(uuid.uuid4())
        events, targets = bench.conversation(case, sid, str(uuid.uuid4()))
        store, _ = converted(sid, events)
        return bench.measure(store, targets, limit)

    def test_quality_on_both_adapters(self):
        with tempfile.TemporaryDirectory() as root:
            disk = bench.comparisons(Path(root).resolve())
        for case, values in disk.items():
            with self.subTest(case=case):
                self.assertEqual(self.sample(case), values)
                self.assertEqual([], values["omissions"])
                self.assertEqual(0, values["duplicate_ids"])
                self.assertEqual(values["bytes"], values["excerpt_bytes"] +
                                 values["index_bytes"] + values["separator_bytes"])
                self.assertEqual(values["estimate"], values["excerpt_estimate"] +
                                 values["index_estimate_delta"])
        self.assertEqual(0, disk["short"]["index_bytes"])
        self.assertEqual(0, disk["short"]["separator_bytes"])
        self.assertEqual([1], disk["quoted"]["refs"]["confirmed"])
        self.assertNotIn("superseded", disk["quoted"]["refs"])
        self.assertEqual([5], disk["en"]["refs"]["confirmed"])
        self.assertEqual([2, 4], disk["en"]["refs"]["superseded"])
        self.assertEqual([2], disk["pt"]["refs"]["preference"])
        self.assertNotIn("confirmed", disk["pt"]["refs"])
        tasks = disk["tasks"]
        self.assertEqual(1, tasks["ids"].count(3))
        self.assertEqual([3], tasks["refs"]["constraint"])
        self.assertEqual([6], tasks["refs"]["superseded"])
        self.assertEqual([2, 9], tasks["refs"]["confirmed"])
        self.assertEqual([5], tasks["refs"]["current"])

    def test_only_real_accents_affect_ranking(self):
        for text in ("Restrição: sim.", "Decisão: testar.", "Próximo passo: ler."):
            for spelling in (text, text.upper()):
                for form in ("NFC", "NFD"):
                    message = unicodedata.normalize(form, spelling)
                    escaped = json.dumps(message)
                    self.assertGreaterEqual(selection.ranking("user", escaped), 10)
                    self.assertEqual(selection.ranking("user", text),
                                     selection.ranking("user", escaped))
                    self.assertEqual(selection.ranking("user", message),
                                     selection.ranking("user", escaped))
                    self.assertLess(selection.ranking("user", json.dumps(escaped)), 10)
                    self.assertEqual(bench.codexp.continuity.interpret("user", message),
                                     bench.codexp.continuity.interpret("user", text))
        self.assertEqual(6, selection.ranking("user", r"restri\u00e"))
        self.assertEqual(1, selection.ranking("user", r"\u00e7\u00e3o:"))

    def test_short_project_cues_only_use_spare_excerpt_budget(self):
        for heading in ("Project: Meadow", "Projeto: Prado", "Task A", "Tarefa B"):
            sid = str(uuid.uuid4())
            texts = ["Goal: design a kite.", "Decision: use Ash.", heading, "Constraint: stay offline.",
                     "Decision: use Pine.", "> Project: quote", "ok", "ok", "ok", "ok", "ok"]
            events = [bench.row(sid, str(n), "user", text, str(n - 1) if n else None)
                      for n, text in enumerate(texts)]
            db, _ = converted(sid, events)
            for budget in (200, 400, 640, 800, 1200, 8000):
                with self.subTest(budget=budget, heading=heading):
                    with patch.object(selection, 'short_heading', return_value=False):
                        plain = bench.codexp.sample(db, budget, set())[1]
                    excerpt, selected, charged = bench.codexp.sample(db, budget, set())
                    self.assertLessEqual(len(excerpt.encode()), charged)
                    self.assertLessEqual(charged, budget)
                    self.assertEqual(plain, [n for n in selected if n != 3])
                    self.assertNotIn(6, selected)
            self.assertIn(heading, excerpt)
            self.assertEqual(selected.count(3), 1)
            self.assertNotIn(3, bench.codexp.sample(db, 8000, set(), after=3)[1])

    def test_budget_and_no_room_for_an_index(self):
        for limit in (0, 199, 200, 320, 511, 1024):
            with self.subTest(limit=limit):
                result = self.sample("tasks", limit)
                self.assertLessEqual(result["bytes"], limit)
                self.assertLessEqual(result["index_bytes"], 512)
                self.assertEqual(bool(result["index_bytes"]), bool(result["separator_bytes"]))
        # A partial index still fits after a short first row. Make the
        # first excerpt long enough to exclude even a single index field.
        self.assertTrue(self.sample("tasks", 200)["index_bytes"])
        sid = str(uuid.uuid4())
        db, _ = converted(sid, [bench.row(sid, "long", "user", "Goal: " + "a"*82)])
        sample = bench.measure(db, ["Goal:"], 200)
        self.assertEqual([1], sample["ids"])
        self.assertEqual(0, sample["index_bytes"])
