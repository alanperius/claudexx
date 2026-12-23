"""Regression suite that forbids opening any database, including in-memory SQLite."""

import contextlib
import fcntl
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parent))
from codexp_cli import codexp as c
from codexp_cli import history as h
from codexp_cli import retrieval, selection
from memory_archive import MemoryArchive
from codexp_cli.progress import Progress
from database_guard import fail_database


def row(sid,mid,role,text=None,parent=None,**extra):
    value={"sessionId":sid,"uuid":mid,"type":role,"parentUuid":parent,
           "timestamp":"2026-01-03T08:03:00.010Z"}
    if text is not None:
        value["message"]={"content":text}
    value.update(extra)
    return value


def line(record):
    return json.dumps(record,ensure_ascii=False).encode()+b"\n"


def converted(sid,rows):
    payload=b"".join(line(event) for event in rows)
    store=MemoryArchive()
    return store,h.convert(io.BytesIO(payload),len(payload),store,sid)


def query(**values):
    base=dict(uuid=None,stats=False,text=[],words=[],file=None,all_branches=False,prior_context=False,
              rank=False,any_term=False,reverse=False,skip=0,budget=12000,start=1,to=None,id=None,
              around=0,limit=20,offset=None)
    return SimpleNamespace(**(base|values))


class Fixture(unittest.TestCase):
    def setUp(self):
        db_guard=patch.object(sqlite3,"connect",fail_database)
        db_guard.start()
        self.addCleanup(db_guard.stop)
        self.temp=tempfile.TemporaryDirectory(prefix="codexp-protected-test-")
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()
        self.profile=self.root/".isolated-claude-fixture"
        self.group=self.profile/"projects"/"-parent"
        self.group.mkdir(parents=True)
        profile_guard = patch.object(h, "PROFILE", self.profile)
        profile_guard.start()
        self.addCleanup(profile_guard.stop)
        configure_guard = patch.object(c, "configure")
        configure_guard.start()
        self.addCleanup(configure_guard.stop)
        self.sid=str(uuid.uuid4())
        self.source=self.group/f"{self.sid}.jsonl"
        self.rows=[row(self.sid,"u1","user","Old fictional requirement: serial Blueberry."),
                   row(self.sid,"a1","assistant","Alternativa descartada: binary fallback.","u1"),
                   row(self.sid,"b","system",parent=None,subtype="compact_boundary",logicalParentUuid="a2"),
                   row(self.sid,"u2","user","Fresh fictional decision: YAML.","b"),
                   row(self.sid,"a2","assistant","Próximo passo: validate three fictional records.","u2")]
        self.source.write_bytes(b"".join(line(item) for item in self.rows))

    def test_exact_uuid_among_ten_and_copy_subprocess_is_simulated(self):
        for number in range(9):
            unrelated=str(uuid.uuid4())
            (self.group/f"{unrelated}.jsonl").write_bytes(
                line(row(unrelated,"unrelated","user",f"Wrong synthetic session {number}")))
        self.assertEqual(len(list(self.group.glob("*.jsonl"))),10)
        self.assertEqual(h.find_source(self.sid,self.profile),self.source)
        event=dict(hook_event_name="UserPromptExpansion",expansion_type="slash_command",
                   command_name="to-codex",command_source="userSettings",
                   command_args="--max --timings --copy",session_id=self.sid,transcript_path=str(self.source))
        output=io.StringIO()
        command=f"codexp --from-claude {self.sid} --profile-dir {self.profile} --max --timings"
        with (patch.object(h,"PROFILE",self.profile),patch.object(h,"profile_projects",return_value=self.group.parent),
              patch.dict(os.environ,{"CLAUDE_CONFIG_DIR":str(self.profile)}),
              patch.object(sys,"stdin",io.StringIO(json.dumps(event))),
              patch.object(c.platform_paths,"clipboard_commands",
                           return_value=(("fixture-copy",), ("fixture-read",))),
              patch.object(c,"clipboard_matches",return_value=True),
              patch.object(c.subprocess,"run",return_value=SimpleNamespace(returncode=0)) as run,
              contextlib.redirect_stdout(output)):
            c.hook()
        self.assertEqual(json.loads(output.getvalue()),{"decision":"block","reason":command})
        self.assertEqual(run.call_args_list[0].kwargs["input"],command.encode())
        self.assertEqual(run.call_args_list[0].args[0],("fixture-copy",))

    def test_rejects_a_fifo_replacing_the_validated_transcript(self):
        real_open = os.open
        replaced = False

        def swap_before_open(name, flags, *args, **kwargs):
            nonlocal replaced
            if name == self.source.name and not flags & getattr(os, "O_PATH", 0):
                self.assertTrue(flags & os.O_NONBLOCK)
                self.source.unlink()
                os.mkfifo(self.source, 0o600)
                replaced = True
            return real_open(name, flags, *args, **kwargs)

        with (patch.object(h.os, "open", side_effect=swap_before_open),
              self.assertRaises(h.TransferError)):
            with h.source_file(self.source, self.sid, self.profile):
                self.fail("A FIFO must not be opened as transcript evidence")
        self.assertTrue(replaced, "The test must replace the transcript immediately before the read open")

    def test_cli_modes_and_rejects_duplicate_flags(self):
        self.assertEqual(c.parse_hook_args("--light --quiet"),("light",False,False,["--quiet"]))
        self.assertEqual(c.parse_hook_args("--deep --verbose --summarize"),("deep",False,True,["--verbose"]))
        self.assertEqual(c.context_budget("light",{"contextWindow":500000})[0],8000)
        self.assertEqual(c.context_budget("deep",{"contextWindow":500000})[0],100000)
        self.assertEqual(c.context_budget("max",{"contextWindow":500000})[0],321000)
        with self.assertRaises(h.TransferError): c.parse_hook_args("--max --max")

    def test_clipboard_timeout_keeps_a_copyable_command(self):
        event=dict(hook_event_name="UserPromptExpansion",expansion_type="slash_command",
                   command_name="to-codex",command_source="userSettings",command_args="--copy",
                   session_id=self.sid,transcript_path=str(self.source))
        captured=io.StringIO()
        with (patch.object(h,"PROFILE",self.profile),patch.object(h,"profile_projects",return_value=self.group.parent),
              patch.dict(os.environ,{"CLAUDE_CONFIG_DIR":str(self.profile)}),
              patch.object(sys,"stdin",io.StringIO(json.dumps(event))),
              patch.object(c.subprocess,"run",side_effect=subprocess.TimeoutExpired("clipboard fixture",5)),
              contextlib.redirect_stdout(captured)):
            c.hook()
        result=json.loads(captured.getvalue())
        self.assertEqual(result["decision"],"block")
        self.assertEqual(result["reason"].splitlines()[0],f"codexp --from-claude {self.sid} --profile-dir {self.profile}")

    def test_redirected_progress_and_quiet_do_not_touch_stdout(self):
        argv=SimpleNamespace(from_claude=self.sid,resume_codex=None,mode="max",context_tokens=None,
                             summarize=False,quiet=False,verbose=True,timings=True,lock_wait=0)
        out,error=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(error):
            self.assertEqual(c.transfer(argv),1)
        self.assertEqual(out.getvalue(),"")
        self.assertIn("Starting transfer",error.getvalue())
        self.assertIn("interactive terminal",error.getvalue())
        self.assertIn("Performance breakdown",error.getvalue())
        self.assertNotIn("\x1b[",error.getvalue())
        argv.quiet=True
        argv.verbose=False
        argv.timings=False
        quiet=io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(quiet):
            self.assertEqual(c.transfer(argv),1)
        self.assertNotIn("Starting transfer",quiet.getvalue())
        self.assertIn("interactive terminal",quiet.getvalue())

    def test_wrong_profile_symlink_and_missing_uuid(self):
        for sid in ("../transcript","123",""):
            with self.assertRaises(h.TransferError): h.session_id(sid)
        other=self.root/"outside"
        other.mkdir()
        (other/"forbidden.jsonl").write_bytes(b"fictional")
        self.source.unlink()
        self.source.symlink_to(other/"forbidden.jsonl")
        with self.assertRaises(h.TransferError): h.find_source(self.sid,self.profile)

    def test_prior_scope_recovers_omitted_cycle_without_relabeling_it(self):
        db,_=converted(self.sid,self.rows)
        self.assertEqual([r["lane"] for r in list(db.rows.values())[:2]],["other","other"])
        ordinary=io.StringIO()
        with contextlib.redirect_stdout(ordinary):
            c.print_history(db,query(start=1,to=2))
        self.assertIn("primeiro registro",ordinary.getvalue())
        self.assertNotIn("Blueberry",ordinary.getvalue())
        recovered=io.StringIO()
        with contextlib.redirect_stdout(recovered):
            c.print_history(db,query(prior_context=True,text=["blueberry"],around=1))
        self.assertIn("serial Blueberry",recovered.getvalue())
        self.assertIn("binary fallback",recovered.getvalue())
        self.assertIn("Ancestralidade não confirmada",recovered.getvalue())
        self.assertNotIn("Fresh fictional",recovered.getvalue())

    def test_multiple_compactions_and_old_links_are_traversed(self):
        example=[row(self.sid,"a","user","Ancient task."),
                 row(self.sid,"b","system",subtype="compact_boundary",logicalParentUuid="a"),
                 row(self.sid,"c","assistant","Mid decision.","b"),
                 row(self.sid,"d","system",subtype="compact_boundary",logicalParentUuid="c"),
                 row(self.sid,"e","assistant","Latest state.","d")]
        db,state=converted(self.sid,example)
        self.assertEqual(state["preserved"],5)
        self.assertTrue(all(db.rows[n]["lane"]=="before_compaction" for n in range(1,5)))

    def test_unfiltered_history_uses_the_same_range_and_order_for_each_scope(self):
        rows = [row(self.sid, "root", "user", "Initial fictitious task.")]
        for number in range(1, 12):
            rows.append(row(self.sid, f"step-{number}", "assistant", f"Fixture stage #{number}.", rows[-1]["uuid"]))
        db, _ = converted(self.sid, rows)
        for seq in (2, 4, 6, 8, 10):
            db.set_lane(db.rows[seq], "other")
        for scope in ("verified", "all", "prior"):
            for reverse in (False, True):
                for mid in (None, "step-5"):
                    options = dict(start=2, end=10, scope=scope, reverse=reverse, mid=mid)
                    unbounded = [row["seq"] for row in h.history_rows(db, **options)]
                    for skip in (0, 1, 3, 10):
                        with self.subTest(scope=scope, reverse=reverse, mid=mid, skip=skip):
                            page = list(h.history_rows(db, page=(2, skip), **options))
                            self.assertEqual(page, [{"seq": seq} for seq in unbounded[skip:skip+2]])

    def test_unfiltered_history_keeps_pagination_and_neighbouring_evidence(self):
        rows = [row(self.sid, "root", "user", "Fictitious first.")]
        for text, mid in (("Fictitious second.", "second"), ("Fictitious third.", "third"),
                          ("Fictitious fourth.", "fourth")):
            rows.append(row(self.sid, mid, "assistant", text, rows[-1]["uuid"]))
        db, _ = converted(self.sid, rows)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            c.print_history(db, query(limit=1, skip=1, around=1, reverse=True))
        body = output.getvalue()
        self.assertLess(body.index("Fictitious third."), body.index("Fictitious second."))
        self.assertIn("Fictitious fourth.", body)
        self.assertNotIn("Fictitious first.", body)
        self.assertIn("--skip 2", body)

    def test_batch_search_exact_unicode_neighbours_dedup_and_pagination(self):
        rows=[row(self.sid,"root","user","Catálogo fictício.")]
        for index in range(90):
            message=f"Unrelated filler {index}."
            if index in (9,18,41,70):
                message="Lítio azul. Decisão técnica: preservação do registo."
            if index==31:
                message="Lítio azul. Outra decisão: não usar concatenação."
            rows.append(row(self.sid,str(index),"assistant",message,rows[-1]["uuid"]))
        db,_=converted(self.sid,rows)
        output=io.StringIO()
        with contextlib.redirect_stdout(output):
            c.print_history(db,query(text=["Lítio azul"],words=["decisão"],around=1,limit=1))
        self.assertIn("Lítio azul",output.getvalue())
        self.assertIn("--skip 1",output.getvalue())
        page=io.StringIO()
        with contextlib.redirect_stdout(page):
            c.print_history(db,query(text=["Lítio azul","conservação"],any_term=True,rank=True,skip=1))
        self.assertEqual(page.getvalue().count("preservação do registo"),1)
        self.assertNotIn("concatenação",page.getvalue())

    def test_long_match_shows_literal_evidence_where_it_occurs(self):
        data=[row(self.sid,"root","user","Fictitious reference."),
              row(self.sid,"huge","assistant","bloco longo. "*15000+"ZEBRA VIOLETA DECISION","root")]
        db,_=converted(self.sid,data)
        output=io.StringIO()
        with contextlib.redirect_stdout(output):
            c.print_history(db,query(text=["zebra violeta"],budget=900))
        self.assertIn("ZEBRA VIOLETA DECISION",output.getvalue())
        self.assertLessEqual(len(output.getvalue().encode()),900)

    def test_max_spans_the_conversation_and_exceeds_old_candidate_cap_when_useful(self):
        rows=[row(self.sid,"root","user","Pedido original: catálogo fictício.")]
        for index in range(400):
            role="assistant" if index%3 else "user"
            text=(f"Decisão {index}. Requisito: entrada fictícia {index}. "
                  f"Alternativa descartada {index}; teste confirmado {index}. ") * 4
            rows.append(row(self.sid,f"turn-{index}",role,text,rows[-1]["uuid"]))
        db,_=converted(self.sid,rows)
        output,chosen,billed=c.sample(db,321000,set())
        self.assertGreater(len(chosen),100)
        self.assertLessEqual(billed,321000)
        for start in range(1,401,100):
            self.assertTrue(any(start<=seq<start+100 for seq in chosen))
        self.assertIn("Pedido original",output)

    def test_repeated_preview_scores_are_local_to_each_plan_and_role(self):
        text = "Decisão fictícia. Preserve o café azul e reteste a integração."
        rows = [row(self.sid, "first", "user", text)]
        for index in range(24):
            role = "assistant" if index % 2 == 0 else "user"
            rows.append(row(self.sid, f"repeat-{index}", role, text, rows[-1]["uuid"]))
        db, _ = converted(self.sid, rows)
        with patch.object(selection, "ranking", wraps=selection.ranking) as rank:
            first = selection.plan(db, 0, set(), (), 6)
            self.assertEqual(rank.call_count, 2)
            self.assertEqual({call.args[0] for call in rank.call_args_list}, {"user", "assistant"})
            self.assertEqual(selection.plan(db, 0, set(), (), 6), first)
            self.assertEqual(rank.call_count, 4)

    def test_legacy_same_digest_does_not_open_database_or_parse_again(self):
        with self.source.open("rb") as file:
            digest=h.hash_prefix(file,self.source.stat().st_size,None,"verify").hexdigest()
        legacy={"uuid":self.sid,"classification":2,"source_bytes":self.source.stat().st_size,
                "sha256":digest,"preserved":5}
        reporter=Progress("max",quiet=True,stream=io.StringIO())
        with (patch.object(h,"archive_report",return_value=legacy),
              patch.object(h,"convert",side_effect=AssertionError("unexpected full scan"))):
            value=h.ingest(self.source,self.root/"unused.sqlite3",self.sid,self.profile,reporter)
        self.assertEqual(value,legacy)
        self.assertEqual(reporter.counts["scanned_records"],0)
        self.assertEqual(reporter.counts["verified_bytes"],legacy["source_bytes"])
        self.assertFalse((self.root/"unused.sqlite3").exists())

    def test_append_scans_only_new_complete_rows_and_rolls_back_ctrl_c(self):
        original=self.source.read_bytes()
        new=line(row(self.sid,"new","assistant","Novidade fictícia.","a2"))
        db=MemoryArchive()
        first=h.convert(io.BytesIO(original),len(original),db,self.sid)
        from hashlib import sha256
        extended=io.BytesIO(original+new+new[:15])
        extended.seek(first["checkpoint"])
        expected=h.convert(extended,len(original)+len(new)+15,db,self.sid,prior=first,raw=sha256(original))
        self.assertEqual(expected["preserved"],first["preserved"]+1)
        self.assertIn("última linha ainda não confirmada",expected["omissions"])
        self.assertEqual(expected["checkpoint"],len(original)+len(new))
        count=len(db.rows)
        with self.assertRaises(KeyboardInterrupt):
            with db.transaction():
                scan=h.Scan(db,self.sid,expected)
                scan.record(row(self.sid,"next","user","Interrupted.","new"),expected["checkpoint"]+10,{})
                scan.flush()
                raise KeyboardInterrupt
        self.assertEqual(len(db.rows),count)

    def test_source_replacement_and_rewrite_cannot_validate_prior_prefix(self):
        with h.source_file(self.source,self.sid,self.profile) as (file,inode):
            expected=h.hash_prefix(file,inode.st_size,None,"hash").hexdigest()
            replacement=self.group/"replacement"
            replacement.write_bytes(self.source.read_bytes())
            replacement.replace(self.source)
            with self.assertRaises(h.TransferError):
                h.stable_source(file,self.source,inode,inode.st_size,expected,None)
        self.source.write_bytes(b"partial")
        with self.source.open("rb") as file:
            with self.assertRaises(h.TransferError):
                h.hash_prefix(file,1000,None,"verify")

    def test_growth_during_scan_rechecks_bytes_already_consumed(self):
        extra=line(row(self.sid,"e","assistant","Fictional append.","a2"))
        with h.source_file(self.source,self.sid,self.profile) as (file,inode):
            db=MemoryArchive()
            report=h.convert(file,inode.st_size,db,self.sid)
            with self.source.open("ab") as writer:
                writer.write(extra)
            stats=Progress(quiet=True,stream=io.StringIO())
            h.stable_source(file,self.source,inode,report["checkpoint"],report["sha256"],stats)
            self.assertEqual(stats.counts["verified_bytes"],report["checkpoint"])
            self.assertEqual(stats.counts["full_reads"],1)
            with self.source.open("r+b") as writer:
                writer.write(b"!")
            with self.assertRaises(h.TransferError):
                h.stable_source(file,self.source,inode,report["checkpoint"],report["sha256"],stats)

    def test_malformed_json_and_unicode_do_not_poison_later_ancestry(self):
        text=line(row(self.sid,"first","user","Café fictício."))
        text+=b"{bad-json\n"+b"\xff\n"+line({"type":["invalid"],"uuid":"bad"})
        text+=line(row(self.sid,"last","assistant","Síntese íntegra.","first"))
        db=MemoryArchive()
        report=h.convert(io.BytesIO(text),len(text),db,self.sid)
        self.assertEqual(report["omissions"]["linha JSON inválida"],2)
        self.assertEqual(report["omissions"]["registro não elegível"],1)
        self.assertEqual(report["preserved"],2)
        self.assertIn("Síntese íntegra.",h.row_text(db.rows[2]))

    def test_redaction_never_includes_fixture_secrets(self):
        from collections import Counter
        for key in ("auth_token", "oauthToken", "client-secret", "credentials",
                    "password", "private_key", "api_key"):
            for separator in (":", "="):
                result = h.clean(f'{key}{separator} fiction-sensitive-marker', Counter())
                self.assertNotIn("fiction-sensitive-marker", result or "")

    def test_metadata_only_change_keeps_the_native_thread(self):
        db,state=converted(self.sid,self.rows)
        state["opening"]=None
        root=self.root/"local"
        root.mkdir(mode=0o700)
        directory=root/"sessions"/self.sid
        directory.mkdir(mode=0o700,parents=True)
        (root/"sessions").chmod(0o700)
        old={"uuid":self.sid,"thread_id":str(uuid.uuid4()),"revision":"prior",
             "archive_classification":state["classification"],"last_seq":state["preserved"],
             "delivered":{}, "injected":[]}
        h.atomic_json(directory/"binding.json",old)
        argv=SimpleNamespace(from_claude=self.sid,resume_codex=None,mode="max",context_tokens=None,
                             summarize=False,quiet=True,verbose=False,timings=False,lock_wait=0)
        actual_stat=Path.stat
        def stub_stat(path,*args,**kwargs):
            if path.name=="history.sqlite3":
                return SimpleNamespace(st_size=123)
            return actual_stat(path,*args,**kwargs)
        with (patch.object(h,"ROOT",root),patch.object(h,"find_source",return_value=self.source),
              patch.object(h,"ingest",return_value=state),
              patch.object(h,"read_archive",side_effect=lambda *_: contextlib.nullcontext(db)),
              patch.object(c,"codex_home",return_value=self.root),
              patch.object(c,"worktrees",return_value=(self.root,[])),
              patch.object(c,"inject",side_effect=AssertionError("metadata should not be reinjected")),
              patch.object(c,"codex_executable",return_value="fixture-codex"),
              patch.object(c.sys.stdin,"isatty",return_value=True),patch.object(c.sys.stdout,"isatty",return_value=True),
              patch.object(c.subprocess,"check_output",return_value=b"--no-daemon"),
              patch.object(c.subprocess,"Popen") as run,patch.object(Path,"stat",stub_stat)):
            run.return_value.__enter__.return_value.wait.return_value=0
            self.assertEqual(c.transfer(argv),0)
            self.assertEqual(c.transfer(argv),0)
        self.assertEqual(run.call_args.args[0][:3],["fixture-codex","resume",old["thread_id"]])
        self.assertIn("--no-daemon", run.call_args.args[0])
        self.assertEqual(json.loads((directory/"binding.json").read_text())["revision"],state["sha256"])

    def test_unconfirmed_injection_remains_blocked(self):
        path=self.root/"binding.json"
        h.atomic_json(path,{"uuid":self.sid,"pending_injection":"fixture"})
        with self.assertRaisesRegex(h.TransferError,"previous transfer is unconfirmed"):
            c.load_binding(path,self.sid,None)
        self.assertEqual(json.loads(path.read_text())["pending_injection"],"fixture")

    def test_lock_wait_reports_and_releases_only_own_reservation(self):
        directory=self.root/"lock-fixture"
        directory.mkdir(mode=0o700)
        calls=[]
        with h.locked(directory):
            with self.assertRaises(h.TransferError):
                with h.locked(directory,wait=.02,on_wait=lambda:calls.append("waiting")):
                    self.fail("overlapping lease")
            with self.assertRaises(KeyboardInterrupt):
                with h.locked(directory,wait=1,on_wait=lambda:(_ for _ in ()).throw(KeyboardInterrupt())):
                    self.fail("overlapping lease")
        self.assertEqual(calls,["waiting"])
        with h.locked(directory):
            pass

    def test_project_and_worktree_detection_with_mocked_git_readings(self):
        project1=self.root/"worktree-a"
        project2=self.root/"worktree-b"
        project1.mkdir()
        project2.mkdir()
        usage=[row(self.sid,"a","assistant",[{"type":"tool_use","id":"a","name":"Read",
                   "input":{"file_path":str(project1/"file.py")}}],cwd=str(self.root)),
               row(self.sid,"b","assistant",[{"type":"tool_use","id":"b","name":"Read",
                   "input":{"file_path":str(project2/"file.py")}}],"a",cwd=str(self.root))]
        db,state=converted(self.sid,usage)
        def git_read(path,*args):
            if args==("rev-parse","--show-toplevel") and path in (project1,project2):
                return os.fsencode(path)
            if args[0]=="status":
                return b" M file.py\x00?? new.py\x00"
            return b""
        with patch.object(h,"PROJECTS",self.root),patch.object(c,"run_git",side_effect=git_read):
            primary,projects=c.worktrees(db,state)
        self.assertEqual({x["root"] for x in projects},{str(project1),str(project2)})
        self.assertEqual(primary,project1)
        self.assertTrue(all(x["unstaged"]==1 and x["untracked"]==1 for x in projects))


if __name__=="__main__":
    unittest.main(verbosity=2)
