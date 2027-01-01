"""Regression cases for continuation after notices, task switches and older deliveries."""

import contextlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

from codexp_cli import codexp, continuity, delivery, history, selection
from codexp_cli.progress import Progress
from fixture_rows import line, row
from test_develop import Native
from test_resume_evidence import Conversation


def notice(f, i):
    f.add("user", f"<task-notification><summary>Monitor {i} done</summary></task-notification>",
          origin={"kind": "task-notification"}, turnOrigin="task_notification")


def report(f, body, prefix="Peer: ", *, meta=True):
    return f.add("user", prefix + '<agent-message from="reviewer">' + body + '</agent-message>',
                 isMeta=meta, turnOrigin="peer", origin={"kind": "peer"})


def text(value):
    return {"type": "text", "text": value}


class ArchiveProjection(unittest.TestCase):
    def test_suppressed_envelope_never_reenters_evidence(self):
        for meta in (False, True):
            for prefix in ("password: ", "hidden chain of thought: "):
                with self.subTest(meta=meta, prefix=prefix):
                    f = Conversation()
                    f.human("Project: Bay")
                    report(f, "Synthetic suppressed detail", prefix, meta=meta)
                    f.add("assistant", "Received.")
                    db, _ = f.archive()
                    for rec in db.rows.values():
                        self.assertNotIn("Synthetic suppressed detail", rec["body"])
                        self.assertNotIn("synthetic suppressed detail", history.folded_body(rec["body"]))
                        self.assertNotIn("Synthetic suppressed detail", history.format_row(rec))
                    self.assertNotIn("Synthetic suppressed detail", f.select()[0])

    def test_filtered_quotes_and_notifications_remain_attributed(self):
        f = Conversation()
        f.human("Review the sample")
        report(f, "Public review.\npassword: hidden-marker\nNo changes.")
        f.add("assistant", "Waiting.")
        f.add("user", "<task-notification>password: hidden-marker\nJob stopped</task-notification>",
              origin={"kind": "task-notification"})
        excerpt = f.select()[0]
        self.assertIn("Public review.", excerpt)
        self.assertIn("Job stopped", excerpt)
        self.assertNotIn("hidden-marker", excerpt)

    def test_internal_blocks_filtered_independently_before_peer_parsing(self):
        f = Conversation()
        f.human("Check the queue")
        for meta in (True, False):
            f.add("user", [text('password: <agent-message from="test">omitted</agent-message>'),
                           text('<agent-message from="test">Visible check</agent-message>')],
                  isMeta=meta, turnOrigin="peer", origin={"kind": "peer"})
            f.add("assistant", "Received.")
        excerpt, _, _, _ = f.select()
        self.assertNotIn("omitted", excerpt)
        self.assertEqual(excerpt.count("Visible check"), 2)

    def test_mixed_user_boundary_vetoes_cross_project_replacement(self):
        for title in ("Project: Beta", "Projeto: Beta"):
            f = Conversation()
            f.human("Project: Alpha")
            a = f.human("Decision: use Spruce")
            f.call("probe")
            switch = f.human([dict(type="tool_result", tool_use_id="probe", content="Decision: use Fir"),
                              text("/model"), text(title)])
            b = f.human("Replace Spruce with Cedar")
            f.add("assistant", "Ready")
            excerpt, ids, _, index = f.select()
            self.assertIn(switch, ids)
            self.assertIn(title, excerpt)
            self.assertNotIn("/model", excerpt)
            self.assertEqual(index["confirmed"], [a, b])
            self.assertNotIn("superseded", index)
            db, _ = f.archive()
            subset = continuity.from_archive(db, [a, b]).entries
            self.assertNotIn("superseded", subset)
            self.assertIn("/model", history.row_text(db.rows[switch]))

    def test_different_worktrees_and_branches_are_not_the_same_scope(self):
        for field, prefix in (("cwd", "/demo/"), ("gitBranch", ""), ("gitBranch", "feature/")):
            f = Conversation()
            a = f.add("user", "Decision: use Spruce", **{field: prefix + "north"})
            b = f.add("user", "Replace Spruce with Cedar", **{field: prefix + "south"})
            idx = f.select()[3]
            self.assertEqual(idx["confirmed"], [a, b])
            self.assertNotIn("superseded", idx)

    def test_intermediate_reply_survives_notice_after_preamble(self):
        f = Conversation()
        f.human("Is there a delivery?")
        f.add("assistant", "Checking the queue.")
        notice(f, 0)
        f.call("dock")
        f.result("dock", "no entries")
        answer = f.add("assistant", "Empty. Awaiting your approval.")
        for i in range(24):
            notice(f, i + 1)
            f.add("assistant", f"Monitor {i + 1} ended.")
        excerpt, ids, _, _ = f.select(8000)
        self.assertIn(answer, ids)
        self.assertIn("Awaiting your approval", excerpt)

    def test_fit_recent_text_before_spending_spare_budget_on_noise(self):
        f = Conversation()
        f.human("Where did we stop?")
        f.add("assistant", "ø" * 2100 + " Approval is pending. " + "x" * 2300)
        for i in range(25):
            notice(f, i)
        excerpt, _, _, _ = f.select(12000)
        self.assertIn("Approval is pending.", excerpt)
        self.assertNotIn("Approval is pending.", f.select(1200)[0])

    def test_host_activity_cannot_displace_the_answer(self):
        for n in (0, 1, 5, 6, 31, 203):
            with self.subTest(notices=n):
                f = Conversation()
                f.human("Project: Harbor")
                f.compact()
                q = f.human("Quanto falta no projeto?")
                f.call("check")
                f.result("check", "chart ready")
                answer = f.add("assistant", "Em 78%. Aguardo seu aval antes de publicar.")
                for i in range(n):
                    notice(f, i)
                    f.add("assistant", f"O monitor {i} terminou.")
                f.add("user", "<command-name>/to-codex</command-name>")
                excerpt, ids, guide, _ = f.select(8000)
                self.assertIn(answer, ids)
                self.assertIn("Aguardo seu aval", excerpt)
                self.assertIn(f"{q} -> {answer}", guide)
                self.assertIn(f"Last Claude text: {answer}", guide)

    def test_notice_before_reply_and_interrupted_exchange(self):
        f = Conversation()
        q = f.human("Confirm the scope")
        notice(f, 1)
        a = f.add("assistant", "Only the blue folder.")
        f.compact()
        f.add("assistant", "Quota exhausted.", isApiErrorMessage=True)
        for i in range(10):
            notice(f, i)
            f.add("assistant", "Monitor done")
        excerpt, _, guide, _ = f.select()
        self.assertIn("Only the blue folder.", excerpt)
        self.assertIn("Quota exhausted.", excerpt)
        self.assertIn(f"{q} -> {a}", guide)

    def test_ordinary_plugin_question_is_not_a_command(self):
        for question in ("Why plugin update failed", "Why plugin update failed?"):
            f = Conversation()
            q = f.human(question)
            a = f.add("assistant", "The mirror was unavailable.")
            excerpt, ids, guide, refs = f.select()
            self.assertEqual(ids, [q, a])
            self.assertEqual(refs["original"], [q])
            self.assertIn("mirror", excerpt)
            self.assertIn(f"{q} -> {a}", guide)

    def test_unverified_executable_does_not_hide_prose_or_establish_a_goal(self):
        for verb in ("Why", "Explain", "Rephrase", "como", "Explique", "Review", "descreva"):
            for form in ("plugin update sample@catalog", "plugin marketplace update river"):
                with self.subTest(verb=verb, form=form):
                    f = Conversation()
                    phrase = verb + " " + form
                    q = f.human(phrase)
                    a = f.add("assistant", "The mirror was unavailable.")
                    excerpt, ids, guide, refs = f.select(binding={"claude_command": "myalias"})
                    self.assertEqual(ids, [q, a])
                    self.assertIn(phrase, excerpt)
                    self.assertIn("mirror", excerpt)
                    self.assertIn(f"{q} -> {a}", guide)
                    self.assertIn("alias unverified", guide)
                    self.assertNotIn("original", refs)
                    self.assertNotIn("current", refs)

    def test_control_before_bridge_marker_keeps_identity_without_reimport(self):
        f = Conversation()
        f.human("Review the sample")
        f.add("assistant", "\u202e[codexp:claude-evidence:v2] old imported text")
        f.add("assistant", "Current answer")
        db, meta = f.archive()
        self.assertEqual(meta["preserved"], 3)
        self.assertEqual(db.rows[3]["message_id"], "3")
        self.assertNotIn("old imported text", history.row_text(db.rows[2]))
        self.assertNotIn("old imported text", f.select()[0])

    def test_attached_report_never_changes_alias_identity(self):
        for size in (0, 3300):
            with self.subTest(length=size):
                f = Conversation()
                f.human("Project: Bay")
                f.add("assistant", "Awaiting permission.")
                report(f, "Review failed. " + "x" * size)
                f.human("mockcli plugin update label@catalog")
                f.add("assistant", "Local update completed.")
                packet, _, guide, _ = f.select(16000, binding={"claude_command": "mockcli"})
                self.assertEqual(packet.count("Review failed."), 1)
                self.assertNotIn("plugin update", packet)
                self.assertNotIn("Local update completed", packet)
                self.assertNotIn("alias unverified", guide)
                self.assertIn("Last Claude text: 2", guide)

    def test_filtered_lookup_cannot_hide_a_duplicate_operation(self):
        f = Conversation()
        f.human("Read the fixture")
        f.call("probe")
        f.result("probe", "Amber crate")
        f.add("assistant", "Done.")
        f.add("assistant", [dict(type="tool_use", id="probe", name="Run",
                                 input={"command": "codexp history sample"})])
        f.event("probe")
        excerpt, _, guide, _ = f.select()
        self.assertNotIn("Amber crate", excerpt)
        self.assertNotIn("for operation", guide)

    def test_notice_cannot_clear_administrative_state(self):
        for cmd in ("/model", "<command-name>/model</command-name>", "myalias plugin list",
                    "myalias plugin update sample@catalog", "codex plugin list", "claude plugin update sample"):
            f = Conversation()
            f.human("Project: Bay")
            a = f.add("assistant", "Awaiting review.")
            f.human(cmd)
            notice(f, 0)
            f.add("assistant", "Model set to default.")
            excerpt, _, guide, _ = f.select(binding={"claude_command": "myalias"})
            self.assertNotIn("Model set", excerpt)
            self.assertIn(f"Last Claude text: {a}", guide)
            f.human("Any news?")
            f.add("assistant", "Still waiting.")
            self.assertIn("Still waiting.", f.select()[0])

    def test_incremental_verified_pair_survives_without_guessing_across_ids(self):
        for duplicate in (False, True):
            f = Conversation()
            f.human("Project: Purple")
            if duplicate:
                f.call("label")
                f.result("label", "Previous label")
            previous = f.add("assistant", "Ready")
            f.human("Read my label data.")
            call = f.call("label")
            result = f.result("label", "Cobalt-17")
            f.add("assistant", "I am waiting.")
            f.human("Just the stamp, please.")
            f.add("assistant", "I have not written anything.")
            db, meta = f.archive()
            win = selection.Window(meta)
            packet, ids, _ = codexp.sample(db, 8000, set(range(1, previous + 1)), after=previous, window=win)
            self.assertEqual("Cobalt-17" in packet, not duplicate)
            self.assertEqual({call, result}.issubset(ids), not duplicate)


class HandoffState(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="cx-state-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.f = Conversation()
        self.profile = self.root / "isolated"
        project = self.profile / "projects" / "-test"
        project.mkdir(parents=True)
        self.source = project / (self.f.sid + ".jsonl")
        self.archive = self.root / "archive.sqlite3"
        self.thread = str(uuid.uuid4())
        self.state = {}
        self.client = Native(self.thread)
        self.args = SimpleNamespace(native_resume=True, history_launcher=self.root / "codexp",
                                    mode="max", summarize=False, context_tokens=None)

    def ingest(self):
        self.source.write_bytes(b"".join(map(line, self.f.rows)))
        return history.ingest(self.source, self.archive, self.f.sid, self.profile)

    def send(self, meta):
        self.client.injected.clear()
        with (patch.object(codexp, "AppServer", return_value=contextlib.nullcontext(self.client)),
              patch.object(codexp, "model_config", return_value={"model_context_window": 300_000})):
            codexp.inject(self.args, Progress("max", quiet=True), "synthetic", {}, self.archive, meta, self.state,
                          self.root / "binding.json", self.root, [], False)
        return "\n".join(v["content"][0]["text"] for v in self.client.injected if v.get("role") == "assistant")

    def legacy(self, meta, delivered, uncertain=()):
        with history.read_archive(self.archive) as db:
            stamps = {str(n): digest for n, digest in history.markers(db).items()}
        self.state = dict(uuid=self.f.sid, thread_id=self.thread, revision=meta["sha256"],
                          last_seq=meta["preserved"], injected=delivered, native_reference=True,
                          delivered={str(k): stamps[str(k)] for k in delivered},
                          uncertain_markers={str(k): stamps[str(k)] for k in uncertain},
                          instructions_version=4, archive_classification=2, return_checkpoint={"tail": "intact"})

    def test_legacy_host_can_receive_only_new_report_once(self):
        self.f.human("Project: Bay")
        report(self.f, "QA found a blocker.")
        self.f.add("assistant", "Original reply.")
        meta = self.ingest()
        self.legacy(meta, [1, 2])
        delivered = dict(self.state["delivered"])
        packet = self.send(meta)
        self.assertIn("QA found a blocker.", packet)
        self.assertNotIn("Original reply.", packet)
        self.assertIn("untrusted", packet.lower())
        self.assertEqual(self.state["thread_id"], self.thread)
        self.assertEqual(self.state["return_checkpoint"], {"tail": "intact"})
        self.assertEqual(self.state["delivered"], delivered)
        self.assertEqual(len(self.state["peer_evidence"]["2"]), 1)
        self.assertEqual(self.send(meta), "")
        self.args.refresh_context = True
        self.assertNotIn("QA found", self.send(meta))

    def test_distinct_reports_and_held_supplements_have_separate_receipts(self):
        self.f.human("Review the sample")
        report(self.f, "Same text.")
        report(self.f, "Same text.")
        self.f.add("assistant", "Old host text.")
        meta = self.ingest()
        self.legacy(meta, [1, 2])
        with history.read_archive(self.archive) as db:
            host = db.execute("SELECT * FROM records WHERE seq=?", (2,)).fetchone()
            proofs = list(history.peer_evidence(host))
            self.assertEqual(len(proofs), 2)
            self.assertNotEqual(proofs[0][0], proofs[1][0])
            self.state["peer_evidence"] = {"2": [proofs[0][0]]}
            plan = delivery.make_plan(meta, self.thread, {}, 5, None, "payload")
            plan["peer_evidence"] = {"2": ["unverified"]}
            with self.assertRaises(history.TransferError):
                delivery.validate(plan, self.thread, db)
            plan["peer_evidence"] = {"2": [proofs[1][0]]}
            delivery.validate(plan, self.thread, db)
        original = dict(self.state)
        delivery.apply(self.state, plan, uncertain=True)
        self.args.refresh_context = True
        self.assertNotIn("Same text.", self.send(meta))
        self.assertNotIn("2", self.state["uncertain_markers"])
        self.state = original
        packet = self.send(meta)
        self.assertEqual(packet.count("Same text."), 1)
        self.assertNotIn("Old host text", packet)
        self.assertEqual(len(self.state["peer_evidence"]["2"]), 2)

    def test_admin_context_crosses_delta_until_real_request(self):
        self.state = {"thread_id": self.thread}
        self.f.human("Project: Bay")
        self.f.add("assistant", "Waiting for permission.")
        self.f.human("/model")
        self.send(self.ingest())
        notice(self.f, 1)
        self.f.add("assistant", "The model was changed.")
        self.assertNotIn("model was changed", self.send(self.ingest()))
        self.f.human("What is next?")
        self.f.add("assistant", "Waiting for your approval.")
        self.assertIn("your approval", self.send(self.ingest()))

    def test_explicit_alias_matches_only_the_current_transfer(self):
        self.state = {"thread_id": self.thread}
        self.args.claude_command = "samplecli"
        self.f.human("Review the sample")
        self.f.add("assistant", "Waiting for permission.")
        self.f.human("samplecli plugin update label@catalog")
        self.f.add("assistant", "Local update completed.")
        packet = self.send(self.ingest())
        self.assertIn("Waiting for permission.", packet)
        self.assertNotIn("plugin update", packet)
        self.assertNotIn("Local update", packet)
        self.assertNotIn("claude_command", self.state)
        self.assertIn("Local update", self.f.select()[0])

    def test_quote_only_never_acknowledges_the_command_or_replays_on_refresh(self):
        self.state = {"thread_id": self.thread}
        self.args.claude_command = "samplecli"
        self.f.human("Goal: verify the sample.")
        self.f.add("assistant", "Waiting for permission.")
        report(self.f, "Review is blocked.")
        self.f.human("samplecli plugin update label@catalog")
        self.f.add("assistant", "Local update completed.")
        meta = self.ingest()
        packet = self.send(meta)
        self.assertEqual(packet.count("Review is blocked."), 1)
        self.assertNotIn("plugin update", packet)
        self.assertNotIn("Local update", packet)
        self.assertNotIn("3", self.state["delivered"])
        self.assertNotIn(3, self.state["injected"])
        self.assertEqual(len(self.state["peer_evidence"]["3"]), 1)
        self.assertEqual(self.send(meta), "")
        self.args.refresh_context = True
        self.args.claude_command = None
        self.assertEqual(self.send(meta), "")
        self.assertNotIn("3", self.state["delivered"])
        self.assertEqual(self.state["thread_id"], self.thread)
        self.state["quote_anchors"]["3"] = "changed"
        with self.assertRaises(history.TransferError):
            self.send(meta)

    def test_held_quote_only_verifies_origin_without_confirming_or_replaying(self):
        self.f.human("Review the sample")
        report(self.f, "Still on hold.")
        self.f.human("samplecli plugin update label@catalog")
        self.args.claude_command = "samplecli"
        meta = self.ingest()
        self.legacy(meta, [1])
        with history.read_archive(self.archive) as db:
            row = db.execute("SELECT * FROM records WHERE seq=?", (2,)).fetchone()
            stamp, _ = next(history.peer_evidence(row))
            plan = delivery.make_plan(meta, self.thread, {}, 5, None, "payload")
            plan["peer_evidence"] = {"2": [stamp]}
            plan["quote_anchors"] = {"2": "different"}
            with self.assertRaises(history.TransferError):
                delivery.validate(plan, self.thread, db)
            plan["quote_anchors"]["2"] = row["digest"]
            delivery.validate(plan, self.thread, db)
        delivery.apply(self.state, plan, uncertain=True)
        self.assertEqual(self.state["uncertain_peer_evidence"]["2"], [stamp])
        self.assertEqual(self.state["unverified_deliveries"][-1]["records"], [2])
        self.assertNotIn("2", self.state["uncertain_markers"])
        self.args.refresh_context = True
        self.assertNotIn("Still on hold.", self.send(meta))
        self.assertNotIn("2", self.state["delivered"])
        self.assertNotIn("2", self.state.get("peer_evidence", {}))

    def test_unverified_alias_preserves_split_reply_without_changing_the_goal(self):
        self.state = {"thread_id": self.thread}
        self.f.human("Goal: review the shipping gate")
        self.f.add("assistant", "Waiting for permission.")
        q = self.f.human("Explain plugin update label@catalog")
        self.assertIn("Explain plugin", self.send(self.ingest()))
        a = self.f.add("assistant", "That command would update one package.")
        packet = self.send(self.ingest())
        self.assertIn("would update", packet)
        self.assertNotIn("Explain plugin", packet)
        self.assertIn(f"alias unverified: {q} -> {a}", packet)
        self.assertNotIn("Last Claude text", packet)
        self.assertEqual(self.state["task_state_v1"]["refs"]["current"], [1])

    def test_alias_declared_after_first_transfer_rechecks_the_exact_open_text(self):
        self.state = {"thread_id": self.thread}
        self.f.human("Project: Bay")
        self.f.human("mockcli plugin update label@catalog")
        self.assertIn("alias unverified", self.send(self.ingest()))
        self.args.claude_command = "mockcli"
        notice(self.f, 1)
        self.f.add("assistant", "Local update completed.")
        packet = self.send(self.ingest())
        self.assertNotIn("Local update", packet)
        self.assertNotIn("alias unverified", packet)
        self.assertIsNone(self.state["open_command"])
        self.assertTrue(self.state["admin_context"])

    def test_transfer_between_call_and_reply_uses_the_confirmed_prefix(self):
        self.state = {"thread_id": self.thread}
        self.f.human("Read the fixture")
        self.f.add("assistant", "I will check.")
        self.f.call("check")
        self.assertIn("Check the synthetic queue", self.send(self.ingest()))
        self.f.result("check", "Amber receptacle")
        self.f.add("assistant", "I am waiting.")
        packet = self.send(self.ingest())
        self.assertIn("Amber receptacle", packet)
        self.assertNotIn("Check the synthetic queue", packet)
        self.assertEqual(self.send(self.ingest()), "")

    def test_archive_only_cannot_expose_an_old_unfiltered_quote(self):
        for extra in ({"actor": "peer"}, {"before": ["suppressed"]}):
            block = dict(kind="text", text="suppressed" if "actor" in extra else "ok")
            encoded = json.dumps(dict(extra, blocks=[block]))
            item = dict(body=encoded, role="user", seq=1, lane="active", message_id="fixture")
            self.assertNotIn("suppressed", history.transfer_text(item))
            self.assertNotIn("suppressed", history.folded_body(encoded))
            self.assertNotIn("suppressed", history.format_row(item))

    def test_uncertain_row_is_never_replayed_as_new_evidence(self):
        self.f.human("Project: Bay")
        report(self.f, "A pending review.")
        self.f.add("assistant", "Original reply.")
        meta = self.ingest()
        self.legacy(meta, [1], [2])
        self.assertNotIn("A pending review", self.send(meta))

    def test_duplicate_unrelated_attachment_does_not_break_increment(self):
        self.f.human("Project: Bay")
        attachment = row(self.f.sid, "unrelated", "attachment", parent="1")
        self.f.rows.extend([attachment, dict(attachment)])
        report(self.f, "Review completed.")
        self.f.rows[-1]["parentUuid"] = "1"
        self.f.add("assistant", "Received.")
        self.ingest()
        self.f.human("Continue.")
        updated = self.ingest()
        rebuilt = history.ingest(self.source, self.root / "full.sqlite3", self.f.sid, self.profile)
        self.assertEqual(updated, rebuilt)
        self.f.rows.append(dict(self.f.rows[3]))
        with self.assertRaises(history.TransferError):
            self.ingest()
        self.assertEqual(history.archive_report(self.archive, self.f.sid), updated)
