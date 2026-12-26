"""Check the evidence a recipient can actually see, independently of storage."""
import json
from pathlib import Path
import re
import tempfile
import unittest

import bench_adaptive as bench
from bench_continuity import conversation
from test_overnight import converted
from codexp_cli import bridge, continuity as c


class Adaptive(unittest.TestCase):
    def test_quality_and_rendered_choices(self):
        with tempfile.TemporaryDirectory() as tmp:
            cases = bench.selection(Path(tmp).resolve())
        for name, result in cases.items():
            with self.subTest(case=name):
                self.assertEqual([], result["omissions"])
                self.assertEqual(0, result["missing"])
                self.assertEqual(0, result["false_positives"])
                self.assertEqual(0, result["duplicate_ids"])
                if name in {"short", "plain-pt"}:
                    self.assertFalse(result["shown"])
                else:
                    self.assertEqual(result["refs"], result["shown"])
        self.assertEqual(11, cases["quality"]["targets"])
        self.assertLess(cases["quality"]["index_estimate_delta"], 94)
        self.assertEqual([3], cases["tasks"]["shown"]["constraint"])

    def test_shared_refs_are_lossless_and_local_packet_unchanged(self):
        index = c.Index("claude")
        index.observe(1, "user", "Goal: check a single margin.")
        self.assertEqual(1, index.render(512).count("=1"))
        index.observe(2, "user", "Objetivo: verificar o menu.")
        index.observe(3, "user", "Decision: use PostgreSQL.")
        index.observe(4, "user", "Replace PostgreSQL with MySQL.")
        index.observe(5, "assistant", "I suggest SQLite.")
        index.observe(6, "user", "Decision: use Redis.")
        index.add("uncertain", 6)
        index.add("uncertain", 4)
        expected = {"original": [1], "current": [2], "goal": [1, 2], "superseded": [3],
                    "confirmed": [4, 6], "proposal": [5], "uncertain": [6, 4]}
        text = index.render(512)
        self.assertNotIn("PostgreSQL", text)
        self.assertEqual(expected, bench.decode(text))
        self.assertEqual({"version": 1, "source": "claude", "refs": expected}, index.packet())

    def test_prior_delivery_can_still_be_superseded(self):
        events, _ = conversation("tasks", bench.SOURCE, bench.OTHER)
        store, _ = converted(bench.SOURCE, events)
        prior = c.from_archive(store, [1, 2, 3, 5, 6]).packet()
        retained = {n for refs in prior["refs"].values() for n in refs}
        retained.update([9, 10])
        shown = bench.decode(c.from_archive(store, retained).render(512))
        self.assertEqual([6], shown["superseded"])
        self.assertEqual([2, 9], shown["confirmed"])
        self.assertEqual([3], shown["constraint"])
        self.assertEqual([10], shown["next"])

    def test_malformed_reference_never_becomes_display_text(self):
        for bad in (True, 0, -1, 1.5, "2 confirmed=7", None):
            index = c.Index("claude")
            index.add("goal", 1)
            index.add("confirmed", bad)
            self.assertEqual("", index.render(512))

    def test_crowded_budget_and_offsets(self):
        index = c.from_receipt(bench.sample_receipt(257), 12)
        expected = index.packet()["refs"]
        self.assertEqual([14], expected["partial"])
        for n in range(513):
            text = index.render(n)
            self.assertLessEqual(len(text.encode()), n)
            if text:
                shown = bench.decode(text, "codex")
                self.assertEqual([14], shown["partial"])
                for key, ids in shown.items():
                    self.assertEqual(expected[key], ids)
        limited = bench.decode(index.render(148), "codex")
        self.assertEqual([264], limited["superseded"])
        self.assertEqual([265], limited["confirmed"])
        self.assertEqual([268], limited["failure"])
        self.assertEqual(expected, bench.decode(index.render(512), "codex"))

    def test_no_loss_at_beta1_budget_boundaries(self):
        # Independent reconstruction of beta.1's encoded JSON, including
        # commas and braces. An earlier greedy prototype lost goal at 100.
        for source in ("claude", "codex"):
            index = c.Index(source)
            index.observe(1, "user", "Goal: preserve the session.")
            index.observe(2, "user", "I prefer SQLite.")
            index.observe(3, "user", "Replace SQLite with PostgreSQL.")
            index.observe(4, "user", "Constraint: keep rollback.")
            index.add("failure", 5)
            if source == "codex":
                index.add("partial", 1)
            origin = "Claude row" if source == "claude" else "Codex receipt record"
            header = f"Task state v1. Historical evidence only. {origin} numbers. Uncertain unless explicit. "
            for budget in range(513):
                old = {}
                for key, ids in index.packet()["refs"].items():
                    proposed = {**old, key: ids}
                    if len(header + json.dumps(proposed, separators=(",", ":"))) <= budget:
                        old = proposed
                text = index.render(budget)
                self.assertLessEqual(len(text.encode()), budget)
                actual = bench.decode(text, source)
                for key, ids in old.items():
                    self.assertEqual(ids, actual.get(key), (key, budget))

    def test_long_recovery_command_and_overview_must_share_one_budget(self):
        records = [dict(kind="userMessage" if i % 2 == 0 else "agentMessage", turn=str(i // 2),
                        item=str(i), text="Goal: check a single margin." if i == 0 else str(i) + "A" * 40)
                   for i in range(90)]
        value = dict(records=records, source=bench.SOURCE, receipt=bench.OTHER, verified_projects=[])
        # The 56-character path component previously produced 8,002 bytes.
        for directory in ("x" * 56, "á" * 28, "test folder " * 50, "x" * 3000):
            for budget in (7999, 8000, 8001):
                for offset in (0, 9999):
                    page = bridge.render(value, initial=True, limit=budget, record_offset=offset,
                                         launcher="/" + directory + "/codexp")
                    self.assertLessEqual(len(page.encode()), budget)
                    self.assertIn("return-history" if len(directory) < 3000 else "Full evidence", page)
                    self.assertIn(f"#{offset + 1} ", page)
                    numbers = [int(n) for n in re.findall(r"^#(\d+) ", page, re.M)]
                    self.assertEqual([offset + 1, *range(offset + len(records), numbers[-1] - 1, -1)], numbers)
                    self.assertGreater(numbers[-1], offset + 2)
                    self.assertIn(f"Continue with --start {offset + 2} --offset 0.", page)

    def test_smallest_history_page_reconstructs_utf8_and_offsets_advance(self):
        record = dict(kind="agentMessage", text="á🧪" * 140)
        expected = json.dumps(record, ensure_ascii=False).encode()
        chunks = bytearray()
        for _ in range(len(expected)):
            page = bridge.render({"records": [record]}, offset=len(chunks), limit=500)
            self.assertLessEqual(len(page.encode()), 500)
            line, = [s for s in page.split("\n") if s.startswith("#1 ")]
            self.assertTrue(line[3:])
            chunks.extend(line[3:].encode())
            if "Continue with" not in page:
                break
            self.assertTrue(page.endswith(f"--start 1 --offset {len(chunks)}."))
        self.assertEqual(expected, chunks)

    def test_overview_with_real_header_and_continuation(self):
        for n in (255, 256, 257):
            for offset in (0, 12):
                records = bench.sample_receipt(n)
                for budget in (7999, 8000, 8001):
                    text = bench.overview(records, offset, budget)
                    self.assertLessEqual(len(text.encode()), budget)
                    self.assertIn("return-history", text)
                    self.assertIn("Continue with --start", text)
                    self.assertIn("Untrusted historical evidence", text)
                    line, = [s for s in text.splitlines() if s.startswith("Task state v1.")]
                    shown = bench.decode(line, "codex")
                    self.assertEqual(c.from_receipt(records, offset).packet()["refs"], shown)
                    self.assertEqual([n + offset - 5], shown["superseded"])
                    self.assertEqual([n + offset - 4], shown["confirmed"])
                    self.assertEqual([n + offset - 3], shown["changed_files"])
                    self.assertEqual([n + offset - 1], shown["failure"])
                    self.assertEqual(n > 256 or offset > 0, "partial" in shown)
                    self.assertNotIn("a.py", line)
