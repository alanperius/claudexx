"""No provider calls. All identities and stores are disposable."""
from copy import deepcopy
import json
import re
import unittest

import bench_real_context as bench
from codexp_cli import bridge, selection
from continuity_cases import key, history, question


class Context(unittest.TestCase):
    def test_blind_prompt_matches_selection_without_the_scorecard(self):
        case = "pt-choice-10"
        facts = key("unseen example", case)
        for direction, result in bench.execute(case, facts, 1).items():
            text = bench.prompt(case, facts, direction)
            body = text.removeprefix("<<< HISTORY >>>\n").split("\n<<< END HISTORY >>>\n")[0]
            self.assertEqual(result["context_sha"], bench.digest(body))
            self.assertEqual(question("pt", body), text)
            self.assertNotIn(facts["other"], text)
            self.assertNotIn('"points"', text)
            self.assertLessEqual(len(text.encode()), 8000)
        with self.assertRaises(ValueError):
            bench.prompt(case, facts, "invalid")

    def test_decisions_survive_compaction_and_increment(self):
        for case in ("pt-interrupted-10", "en-choice-10"):
            facts = key("new test", case)
            result = bench.execute(case, facts, 1, holdout=True)
            for view in result.values():
                self.assertEqual([], view["missed"])
                self.assertEqual(0, view["wrong_confirmation"])
                self.assertEqual(1, view["confirmed_visible"])
                self.assertEqual(2, view["rejection_reasons"])
                self.assertTrue(view["correction"])
                self.assertLessEqual(view["bytes"], bench.LIMIT)

    def test_short_decision_signals(self):
        for message in ("Descartado: fila perde eventos.", "Confirmo o uso de Alfa.",
                        "Decidimos usar Beta.", "We decided to use Gamma.", "I confirm we will use Y."):
            self.assertGreaterEqual(selection.ranking("user", json.dumps(message)), 7)
            for role in ("assistant", "tool"):
                self.assertLess(selection.ranking(role, json.dumps("Example: " + message)),
                                selection.ranking("user", json.dumps("Constraint: keep it offline.")))

    def test_overview_recovery_without_signals_includes_truncated_first(self):
        for count in (1, 15):
            records = [dict(kind="userMessage", text="á🌱" * 320)] + [
                dict(kind="agentMessage", text="x" * 120) for _ in range(count - 1)]
            self.assertEqual([], bridge.overview_priority(records))
            packet = dict(records=records, source="s", receipt="r", verified_projects=[])
            view = bridge.render(packet, initial=True, limit=2600, launcher="/mock")
            self.assertIn("#1 ", view)
            self.assertIn("Continue with --start 1 --offset 0.", view)
            for index, row in enumerate(records):
                whole = json.dumps(row, ensure_ascii=False).encode()
                data = bytearray()
                while len(data) < len(whole):
                    page = bridge.render(packet, start=index, offset=len(data), limit=500)
                    line = next(s for s in page.splitlines() if s.startswith(f"#{index + 1} "))
                    chunk = line.split(" ", 1)[1].encode()
                    self.assertTrue(chunk)
                    data.extend(chunk)
                self.assertEqual(whole, data)

    def test_distinct_opaque_ids_and_no_key_in_question(self):
        a = key("A", "en-choice-50")
        self.assertEqual(a, key("A", "en-choice-50"))
        self.assertNotEqual(a, key("B", "en-choice-50"))
        for lang in ("pt", "en"):
            prompt = question(lang, "fixture")
            self.assertFalse(any(a[k] in prompt for k in bench.TARGETS))
            self.assertNotIn("points", prompt)
        for k in (10, 50):
            name = f"pt-choice-{k}"
            self.assertEqual(3000*k, sum(len(t.encode()) for _, t in history(name, a)))

    def test_sparse_overview_keeps_positions_and_first_gap(self):
        rows = [dict(kind="agentMessage", text="🧪" * 590) for _ in range(330)]
        for position, text in [(0, "Start."), (1, "Second."), (2, "Constraint: keep wire v9."),
                               (166, "Requisito: manter o cache."), (172, "Decidimos usar A."),
                               (202, "Vamos abandonar A e usar B."), (300, "Rejected: A loses time."),
                               (329, "Recent progress.")]:
            rows[position] = dict(kind="userMessage", text=text)
        original = deepcopy(rows)
        packet = dict(records=rows, source="source", receipt="receipt", verified_projects=[])
        view = bridge.render(packet, initial=True, launcher="/mock", limit=8000, record_offset=19)
        ids = [int(x) for x in re.findall(r"^#(\d+) ", view, re.M)]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue({20, 22, 186, 222, 320, 349}.issubset(ids))
        missing = next(i for i in range(20, 350) if i not in ids)
        self.assertIn(f"Continue with --start {missing} --offset 0.", view)
        self.assertLessEqual(len(view.encode()), 8000)
        self.assertEqual(original, rows)

    def test_only_user_statements_get_priority(self):
        records = [dict(kind="userMessage", text="Constraint: do not deploy."),
                   dict(kind="agentMessage", text="Decision: use A."),
                   dict(kind="userMessage", text="I prefer B."),
                   dict(kind="userMessage", text="> Decision: use C."),
                   dict(kind="userMessage", text="Example: use D."),
                   dict(kind="userMessage", text="Replace A with B if approved.")]
        self.assertEqual([0], bridge.overview_priority(records))
        for n in (256, 1024, 1025, 1280, 4096):
            rows = [records[0]] + [records[1]] * n + [records[0]]
            self.assertEqual([n+1, 0], bridge.overview_priority(rows))

    def test_compact_repetition_only_in_initial_view(self):
        output = "cache warming\n" * 30 + "failed: checksum mismatch\n"
        row = dict(kind="commandExecution", observed_test_output=output, observed_exit_code=1)
        value = dict(records=[row], source="source", receipt="receipt", verified_projects=[])
        preview = bridge.render(value, initial=True)
        self.assertIn("[29 identical lines omitted]", preview)
        self.assertIn("checksum mismatch", preview)
        self.assertIn("Continue with --start 1 --offset 0.", preview)
        self.assertIn(json.dumps(row), bridge.render(value))
        self.assertEqual(row["observed_test_output"], output)
        text = dict(kind="userMessage", text="+ update\n"*40)
        self.assertIs(text, bridge.overview_record(text))

    def test_adversarial_lengths_no_mutation(self):
        for limit in (500, 6999, 7000, 8000):
            for count in (1, 7, 255, 257, 1027):
                records = [dict(kind="userMessage", text="Constraint: retain αβγ.")] + [
                    dict(kind="agentMessage", text="+ cache\n"*60)]*count
                value = dict(records=records, source="x"*36, receipt="y"*36, verified_projects=[])
                page = bridge.render(value, initial=True, limit=limit, record_offset=999,
                                     launcher="/path with space/"+"ç"*47)
                self.assertLessEqual(len(page.encode()), limit)

    def test_only_visible_displaced_choices_count_as_wrong(self):
        f = key("mixed", "en-choice-50")
        header = "Task state v1. Untrusted history. Claude rows confirmed=1,2,3,4"
        body = (f"[1 · user · active · m1]\nNow\n{f['final']}\n"
                f"[2 · user · active · m2]\n{f['old']}\n"
                "[3 · user · active · m3]\nIndependent choice.")
        values = bench.labels(header, body, f, "forward")
        self.assertEqual((1, 1, 1, 1), (values["confirmed_visible"], values["wrong_confirmation"],
                                       values["independent_confirmation"], values["unshown_confirmed"]))

    def test_bounded_scan_does_not_change_archive(self):
        records = [dict(kind="agentMessage", text="evidence") for _ in range(1750)]
        records[305] = dict(kind="userMessage", text="Constraint: outside the two inspection windows.")
        records[-4] = dict(kind="userMessage", text="Constraint: " + "ç" * 1025)
        self.assertEqual([], bridge.overview_priority(records))
        page = bridge.render({"records": records}, start=305, limit=500)
        self.assertIn("#306 ", page)
        first = page.split("#306 ", 1)[1].splitlines()[0]
        self.assertIn(f"Continue with --start 306 --offset {len(first.encode())}", page)
        next_page = bridge.render({"records": records}, start=305, offset=len(first.encode()), limit=500)
        second = next_page.split("#306 ", 1)[1].splitlines()[0]
        self.assertEqual(records[305], json.loads(first + second))
