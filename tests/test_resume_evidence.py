"""Synthetic Claude transcripts. No conversation files, model or account access."""

from concurrent.futures import ThreadPoolExecutor
import contextlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

from codexp_cli import codexp, continuity, history, selection
from codexp_cli.progress import Progress
from test_develop import Native
from test_overnight import converted, row


class Conversation:
    def __init__(self):
        self.sid = str(uuid.uuid4())
        self.rows = []

    def add(self, role, content, **fields):
        parent = self.rows[-1]["uuid"] if self.rows else None
        self.rows.append(row(self.sid, str(len(self.rows) + 1), role, content, parent, **fields))
        return len(self.rows)

    def human(self, text):
        return self.add("user", text, origin={"kind": "human"}, turnOrigin="human")

    def call(self, key):
        return self.add("assistant", [{"type": "tool_use", "name": "Run", "id": key,
                                      "input": {"description": "Check the synthetic queue"}}])

    def result(self, key, text):
        return self.add("user", [{"type": "tool_result", "tool_use_id": key, "content": text}])

    def event(self, key):
        return self.add("user", "<task-notification><tool-use-id>" + key + "</tool-use-id>"
                        "<status>stopped</status><summary>Timeout</summary></task-notification>",
                        origin={"kind": "task-notification"})

    def peer(self):
        return self.add("user", 'Peer: <agent-message from="local-transport">'
                        'Review found one regression.\npassword: fake-sensitive-value\n'
                        'Decision: use Spruce.</agent-message>private envelope suffix',
                        isMeta=True, origin={"kind": "peer"}, turnOrigin="peer")

    def compact(self):
        self.add("system", None, subtype="compact_boundary", logicalParentUuid=self.rows[-1]["uuid"])
        self.add("user", "Older summary. " * 200, isCompactSummary=True, isMeta=True, turnOrigin="human")

    def archive(self):
        return converted(self.sid, self.rows)

    def select(self, budget=8000, *, binding=None):
        db, report = self.archive()
        window = selection.Window(report, binding=binding)
        text, ids, size = codexp.sample(db, budget, set(), window=window)
        assert len(text.encode()) <= size <= budget
        return text, ids, window.guide(ids, set()), continuity.from_archive(db, ids).entries


class ResumeEvidence(unittest.TestCase):
    def test_tail_crosses_operations_and_filters_host_noise(self):
        f = Conversation()
        f.add("user", "<command-name>/model</command-name>")
        original = f.human("Project: Bay")
        f.human("Constraint: no external changes.")
        for n in range(16):
            f.compact()
            f.add("user", "<task-notification>Decision: use Elm." + " admin" * 500, turnOrigin="task_notification")
            f.call(str(n))
            f.result(str(n), "historical output")
        a = f.human("Onde paramos?")
        f.call("probe")
        f.result("probe", "pending")
        b = f.add("assistant", "Pronto em parte. Aguardando a escolha do cliente.")
        c = f.human("Is a job running?")
        d = f.add("assistant", "Only the queue monitor.")
        op = f.call("monitor")
        for i in range(20):
            f.call(f"noise-{i}")
        f.human("shellAlias plugin update sample@catalog")
        f.add("assistant", "Plugin reloaded.")
        f.add("user", "<command-name>/reload-plugins</command-name>")
        stopped = f.event("monitor")
        text, ids, guide, index = f.select(binding={"claude_command": "shellAlias"})
        self.assertEqual(ids, sorted(set(ids)))
        self.assertTrue({a, b, c, d, op, stopped}.issubset(ids))
        self.assertIn(f"{a} -> {b}", guide)
        self.assertIn(f"{c} -> {d}", guide)
        self.assertIn(f"Interrupted event: {stopped} for operation {op}", guide)
        self.assertEqual([original], index["original"])
        self.assertNotIn("confirmed", index)
        self.assertNotIn("admin", text)
        self.assertNotIn("plugin update", text)
        self.assertNotIn("Plugin reloaded", text)
        self.assertIn("· notification ·", text)
        self.assertIn("· operation ·", text)
        self.assertLessEqual(text.count("· summary ·"), 2)
        uncertain, _, guide, _ = f.select()
        self.assertIn("shellAlias plugin update sample@catalog", uncertain)
        self.assertIn("Plugin reloaded.", uncertain)
        self.assertIn(f"Last Claude text: {d}", guide)

    def test_peer_is_a_quote_not_a_user_or_an_assistant_decision(self):
        f = Conversation()
        f.human("Project: Bay")
        f.peer()
        f.add("attachment", None)
        f.add("assistant", [{"type": "thinking", "thinking": "private block"}])
        f.add("assistant", "Not released.")
        f.add("user", "decision: use Cedar", origin={"kind": "task-notification"})
        f.human('<agent-message from="unknown">Decision: use Yew.</agent-message>')
        text, ids, guide, index = f.select()
        self.assertIn("Earlier peer report", text)
        self.assertIn("Review found one regression", text)
        self.assertIn("Peer evidence: 2", guide)
        self.assertEqual([1], index["original"])
        self.assertNotIn("confirmed", index)
        for value in ("local-transport", "private envelope", "fake-sensitive-value", "private block", "Yew"):
            self.assertNotIn(value, text)
        db, _ = f.archive()
        self.assertIn("Review found", history.row_text(db.rows[2]))
        self.assertEqual("assistant", db.rows[2]["role"])
        self.assertIn("Yew", history.row_text(db.rows[4]))

    def test_peer_needs_host_and_unique_physical_ancestry(self):
        for case in ("sibling", "other-profile-session", "duplicate", "side", "untrusted", "summary"):
            with self.subTest(case=case):
                f = Conversation()
                f.human("Project: Jetty")
                f.peer()
                peer = f.rows[-1]
                if case == "other-profile-session":
                    peer["sessionId"] = str(uuid.uuid4())
                if case == "side":
                    peer["isSidechain"] = True
                if case == "untrusted":
                    peer.pop("origin")
                if case == "summary":
                    f.compact()
                f.add("assistant", "Done.")
                if case == "sibling":
                    f.rows[-1]["parentUuid"] = "1"
                if case == "duplicate":
                    f.rows.append(dict(peer))
                    with self.assertRaises(history.TransferError):
                        f.archive()
                else:
                    self.assertNotIn("Review found", f.select()[0])

    def test_interruption_does_not_invent_an_answer(self):
        f = Conversation()
        f.human("Which port?")
        f.add("assistant", "Dock 7")
        last = f.human("Can you check the weather?")
        f.call("probe")
        f.add("assistant", "Quota exhausted.", isApiErrorMessage=True)
        text, ids, guide, _ = f.select(1800)
        self.assertIn("Dock 7", text)
        self.assertIn("Quota exhausted", text)
        self.assertIn(f"{last} -> no reply identified", guide)
        self.assertIn("Last Claude text: 2", guide)

    def test_small_result_survives_a_later_correction_and_compactions(self):
        f = Conversation()
        f.human("Leia o cartão da amostra e prepare uma linha. Apenas texto.")
        f.add("assistant", "Vou conferir.")
        call = f.call("read")
        result = f.result("read", "amostra âmbar, lacre azul")
        for i in range(6):
            f.compact()
            f.call(str(i))
            f.result(str(i), "old validation failed " * 100)
        update = f.human("Quero só as cores, na ordem inversa.")
        reply = f.add("assistant", "A montagem da linha ficou pendente.")
        text, ids, _, _ = f.select(8000)
        self.assertTrue({call, result, update, reply}.issubset(ids))
        self.assertEqual(text.count("amostra âmbar"), 1)
        self.assertLess(text.index("lacre azul"), text.index("ordem inversa"))
        # A verified supporting result used to hit the generic 7% log
        # allowance here even though its whole operation fits comfortably.
        medium, ids, _, _ = f.select(1300)
        self.assertTrue({call, result, update, reply}.issubset(ids))
        self.assertEqual(medium.count("amostra âmbar"), 1)
        # Insufficient total room for both halves remains all-or-nothing.
        short, ids, _, _ = f.select(510)
        self.assertTrue({update, reply}.issubset(ids))
        self.assertNotIn(call, ids)
        self.assertNotIn(result, ids)
        self.assertNotIn("amostra âmbar", short)

    def test_no_pair_promotion_across_unsafe_or_ambiguous_edges(self):
        for case in ("sensitive", "lookup", "redacted", "duplicate-id", "duplicate-result", "interrupted",
                     "admin", "compacted", "changed-task", "unlinked", "other-workspace", "cycle", "fork"):
            with self.subTest(case=case):
                f = Conversation()
                f.human("Read the fixture card, no edits.")
                call = f.call("card")
                if case in ("lookup", "sensitive"):
                    command = "codexp history sample" if case == "lookup" else "cat .env"
                    f.rows[-1]["message"]["content"][0]["input"]["command"] = command
                if case == "interrupted":
                    f.add("assistant", "Stopped.", isApiErrorMessage=True)
                if case == "admin":
                    f.human("/model")
                if case == "compacted":
                    f.compact()
                if case == "changed-task":
                    f.human("Different question")
                f.result("card", "password: blue-moon" if case == "redacted" else "blue-moon")
                if case == "duplicate-id":
                    f.call("card")
                if case == "duplicate-result":
                    f.result("card", "second")
                if case == "other-workspace":
                    f.rows[call-1]["cwd"], f.rows[call]["cwd"] = "/fixture/a", "/fixture/b"
                if case == "fork":
                    f.rows[-1]["parentUuid"] = "1"
                if case == "cycle":
                    f.rows[0]["parentUuid"] = f.rows[-1]["uuid"]
                f.add("assistant", "I paused before formatting.")
                if case == "unlinked":
                    for record in f.rows:
                        record["parentUuid"] = None
                text, _, _, _ = f.select()
                self.assertNotIn("blue-moon", text)
                self.assertNotIn("Check the synthetic queue", text)

    def test_truncated_associations_cannot_establish_unique_tool_ids(self):
        for kind in ("tool_use", "tool_result"):
            with self.subTest(kind=kind):
                f = Conversation()
                f.human("Which crate?")
                f.call("probe")
                f.result("probe", "Amber crate")
                f.add("assistant", "I am checking.")
                keys = ["probe"] + ["another-operation-" + str(i).zfill(24) for i in range(100)]
                if kind == "tool_use":
                    f.add("assistant", [dict(type=kind, id=key, name="Check", input={}) for key in keys])
                else:
                    f.add("user", [dict(type=kind, tool_use_id=key, content="ok") for key in keys])
                f.add("assistant", "Report still pending.")
                f.event("probe")
                text, _, guide, _ = f.select()
                self.assertNotIn("Amber crate", text)
                self.assertNotIn("for operation", guide)

    def test_mixed_archive_after_rollback_never_proves_unique_ids(self):
        for kind in ("call", "result"):
            with self.subTest(kind=kind):
                f = Conversation()
                f.human("Read the fixture card.")
                f.call("probe")
                f.result("probe", "Amber crate")
                f.add("assistant", "Checking.")
                if kind == "call":
                    duplicate = f.call("probe")
                else:
                    duplicate = f.result("probe", "Other crate")
                f.add("assistant", "I am waiting.")
                f.event("probe")
                db, report = f.archive()
                # An older writer appended an unannotated row to a newer
                # archive and replaced its report. The source is unavailable.
                old = db.rows[duplicate]
                body = json.loads(old["body"])
                old["body"] = json.dumps({k: body[k] for k in ("blocks", "summary")}, sort_keys=True)
                report.pop("attribution")
                window = selection.Window(report)
                text, ids, _ = codexp.sample(db, 8000, set(), window=window)
                self.assertIn("I am waiting.", text)
                self.assertNotIn("Amber crate", text)
                self.assertNotIn("for operation", window.guide(ids, set()))
                self.assertIn("Amber crate", history.row_text(db.rows[3]))

    def test_incremental_notice_never_assumes_id_unique_outside_the_delta(self):
        f = Conversation()
        f.human("Check the fixture.")
        f.call("again")
        f.result("again", "Earlier result")
        f.human("Check once more.")
        f.call("again")
        f.event("again")
        db, report = f.archive()
        window = selection.Window(report)
        text, ids, _ = codexp.sample(db, 8000, set(), after=3, window=window)
        self.assertIn("stopped", text)
        self.assertNotIn("for operation", window.guide(ids, set()))

    def test_pair_repair_distinguishes_confirmed_and_uncertain_halves(self):
        f = Conversation()
        prompt = f.human("Prepare a label.")
        call = f.call("box")
        result = f.result("box", "Shelf Delta")
        reply = f.add("assistant", "Not drafted.")
        db, report = f.archive()
        def repair(known, held=()):
            confirmed = {str(n): db.rows[n]["digest"] for n in known}
            previous = set(known).union(held)
            return codexp.sample(db, 8000, previous, window=selection.Window(report, confirmed),
                                 repair=reply, fingerprints=[db.rows[n]["digest"] for n in previous])[:2]
        text, ids = repair([prompt, call, reply])
        self.assertEqual(ids, [result])
        self.assertIn("Related row 2 previously delivered", text)
        self.assertIn("Shelf Delta", text)
        self.assertNotIn("Check the synthetic queue", text)
        self.assertEqual(repair([prompt, reply], [call]), ("", []))
        self.assertEqual(repair([prompt, call, result, reply]), ("", []))

    def test_isolated_sessions_in_shared_directory(self):
        tags = [uuid.uuid4().hex for _ in range(10)]
        def linked(tag):
            f = Conversation()
            f.add("user", "Project: " + tag, cwd="same")
            f.add("assistant", "Test still pending.", cwd="same")
            f.add("user", "/effort low", cwd="same")
            return f.select()[0]
        with ThreadPoolExecutor(max_workers=10) as workers:
            for tag, text in zip(tags, workers.map(linked, tags)):
                self.assertEqual([tag], [value for value in tags if value in text])

    def test_upgrade_fills_the_gap_exactly_once_and_leaves_prior_turns_intact(self):
        import tempfile
        from pathlib import Path
        f = Conversation()
        f.add("user", "<command-name>/model</command-name>")
        f.human("Which release gate remains?")
        f.add("assistant", "Approval is pending.")
        f.add("user", "Do not repeat me.")
        db, report = f.archive()
        thread = str(uuid.uuid4())
        old = {str(n): db.rows[n]["digest"] for n in (1, 2)}
        held = {"4": db.rows[4]["digest"]}
        state = dict(uuid=f.sid, thread_id=thread, revision=report["sha256"], last_seq=4,
                     delivered=dict(old), injected=[1, 2], uncertain_markers=held, archive_classification=2,
                     native_reference=True, instructions_version=4, task_state_v1={"refs": {"original": [1]}},
                     return_checkpoint={"tail": "still-here"})
        client = Native(thread)
        with (tempfile.TemporaryDirectory() as folder,
              patch.object(codexp, "AppServer", return_value=contextlib.nullcontext(client)),
              patch.object(history, "read_archive", return_value=contextlib.nullcontext(db)),
              patch.object(codexp, "model_config", return_value={"model_context_window": 300_000})):
            root = Path(folder)
            args = SimpleNamespace(native_resume=True, history_launcher=root/"codexp",
                                   mode="max", summarize=False, context_tokens=None)
            def send():
                return codexp.inject(args, Progress("max", quiet=True), "synthetic", {}, root, report, state,
                                     root/"binding.json", root, [], False)[0]
            args.preview = True
            self.assertEqual(send(), [3])
            self.assertEqual(state["instructions_version"], 4)
            self.assertFalse(client.injected)
            args.preview = False
            self.assertEqual(send(), [3])
            self.assertEqual(send(), [])
            self.assertEqual(state["thread_id"], thread)
            self.assertEqual(state["return_checkpoint"], {"tail": "still-here"})
            self.assertEqual(state["task_state_v1"]["refs"]["original"], [2])
            self.assertEqual(state["uncertain_markers"], held)
            self.assertEqual(state["delivered"], {**old, "3": db.rows[3]["digest"]})
            self.assertEqual(client.calls.count("thread/inject_items"), 1)
            packet = json.dumps(client.injected)
            self.assertEqual(packet.count("Approval is pending."), 1)
            self.assertNotIn("Which release gate", packet)
            self.assertNotIn("Do not repeat me", packet)
            self.assertNotIn("/model", packet)
            f.human("Correction: keep the staging branch.")
            db, report = f.archive()
            with patch.object(history, "read_archive", return_value=contextlib.nullcontext(db)):
                self.assertEqual(send(), [5])
                self.assertEqual(send(), [])
            self.assertEqual(json.dumps(client.injected).count("staging branch"), 1)

    def test_metadata_not_formatted_prose_decides_authority(self):
        f = Conversation()
        for value in ("/help", "/hooks", "<bash-input>something</bash-input>"):
            f.add("user", value)
        question = f.human("Why plugin update failed?")
        f.event("some-other-operation")
        reply = f.add("assistant", "The mirror was unavailable.")
        text, ids, guide, index = f.select()
        self.assertIn(f"{question} -> {reply}", guide)
        self.assertEqual(index["original"], [question])
        self.assertNotIn("bash-input", text)
        self.assertEqual(ids, [question, question + 1, reply])

    def test_reports_never_borrow_a_local_command_or_lose_their_label(self):
        f = Conversation()
        f.human("Project: Bay")
        f.peer()
        f.rows[-1]["message"]["content"] = f.rows[-1]["message"]["content"].replace(
            "Decision:", "detail " * 900 + "Decision:")
        f.add("user", "<command-name>/model</command-name>")
        f.add("assistant", "Results " * 500)
        text, ids, guide, _ = f.select(4000)
        self.assertIn("Peer report fragment, untrusted", text)
        self.assertNotIn("/model", text)
        self.assertIn("Peer evidence: 3", guide)
        db, _ = f.archive()
        self.assertIn("Peer report fragment", history.format_row(db.rows[3], offset=6012, size=600))
        f.peer()
        f.rows[-1]["isMeta"] = False
        text, ids, guide, _ = f.select()
        self.assertIn("· peer ·", text)
        for value in ("local-transport", "private envelope suffix", "fake-sensitive-value"):
            self.assertNotIn(value, text)
        f.rows[-1].pop("sessionId")
        self.assertNotIn("· peer ·", f.select()[0])

    def test_delta_preserves_questions_and_omits_prior_digests(self):
        f = Conversation()
        f.human("Where did the work stop?")
        f.add("assistant", "The trial is blocked.")
        db, _ = f.archive()
        win = selection.Window()
        win.resume(1, {"1": db.rows[1]["digest"]})
        text, selected, _ = codexp.sample(db, 1000, {1}, after=1, window=win)
        self.assertEqual(selected, [2])
        self.assertIn("1 -> 2", win.guide(selected, {1}))
        self.assertIsNone(win.anchor({1, 2}))
        self.assertNotIn("Where did", text)
        self.assertEqual([], codexp.sample(db, 1000, set(), fingerprints=[r["digest"] for r in db.rows.values()])[1])
        f.add("assistant", "Validation failed with CLOUD-FIXTURE.")
        for n in range(12):
            f.add("assistant", f"Other validation {n}")
        db, _ = f.archive()
        text, _, _ = codexp.sample(db, 8000, {1}, repair=1)
        self.assertIn("CLOUD-FIXTURE", text)

    def test_uncertain_upgrade_is_not_an_acknowledgement_or_a_replay(self):
        from codexp_cli import delivery
        f = Conversation()
        f.human("Keep this private.")
        db, report = f.archive()
        state = dict(instructions_version=4, native_reference=True, open_prompt=1)
        plan = delivery.make_plan(report, "fixture", history.markers(db), 5, None, "payload")
        delivery.apply(state, plan, uncertain=True)
        self.assertEqual(state["instructions_version"], 4)
        self.assertEqual(state["uncertain_instructions_version"], 5)
        self.assertNotIn("open_prompt", state)
        self.assertNotIn("delivered", state)
        self.assertFalse(codexp.needs_native_reference(state, True))
