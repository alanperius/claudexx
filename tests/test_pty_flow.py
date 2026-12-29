"""PTY + stdio protocol regression with a fake Codex and database calls forbidden."""

import contextlib
import errno
import fcntl
import io
import json
import os
from pathlib import Path
import pty
import selectors
import signal
import sqlite3
import struct
import subprocess
import sys
import tempfile
import termios
import time
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "claudexx"))
from codexp_cli import codexp as c
from codexp_cli import bridge, history as h
from memory_archive import MemoryArchive
from fixture_rows import line, row
from database_guard import fail_database


SENTINEL="fictional-history-proof-21"
SID="23451000-0000-4000-8000-012345678900"
OTHER="76542000-0000-4000-8000-012345678900"
THREAD="aaaa0000-0000-4000-8000-012345678900"
FAKE=r'''
import json, os, pathlib, sys, time
root=pathlib.Path(os.environ["CODEXP_PTY_FIXTURE"])
state=root/"simulated-thread.json"
thread="aaaa0000-0000-4000-8000-012345678900"
if sys.argv[1]=="resume":
    document=json.loads(state.read_text())
    assert sys.argv[2]==thread
    joined=json.dumps(document)
    assert "fictional-history-proof-21" in joined
    assert "other-fictional-thread" not in joined
    expected=2 if "fictional-delta-42" in joined else 1
    assert document["injections"]==expected
    assert json.dumps(document["items"]).count("fictional-history-proof-21")==1
    document["interactions"]+=1
    document.setdefault("launchers", []).append(pathlib.Path(sys.argv[0]).name)
    if document["interactions"] == 1:
        document["turns"] = [{"id": "turn1", "status": "completed", "items": [
            {"id": "orig", "type": "agentMessage", "text": document["items"][-1]["content"][0]["text"]},
            {"id": "new", "type": "agentMessage", "text": "synthetic-codex-decision-63"}]}]
    state.write_text(json.dumps(document))
    print("Mock Codex TUI ready with selected evidence.",flush=True)
    time.sleep(.10)
    raise SystemExit(0)
assert sys.argv[1]=="app-server"
for raw in sys.stdin:
    call=json.loads(raw)
    method=call.get("method")
    if "id" not in call:
        continue
    if method=="initialize":
        answer={}
    elif method=="thread/start":
        assert not state.exists()
        answer={"thread":{"id":thread},"activePermissionProfile":{"id":":read-only"}}
    elif method=="thread/resume":
        assert state.exists() and call["params"]["threadId"]==thread
        answer={"thread":{"id":thread},"activePermissionProfile":{"id":":read-only"}}
    elif method=="thread/read":
        assert call["params"]["threadId"]==thread
        answer={"thread":{"id":thread,"status":{"type":"notLoaded"}}}
    elif method=="thread/turns/list":
        assert call["params"]["threadId"]==thread
        answer={"data":json.loads(state.read_text())["turns"],"nextCursor":None}
    elif method=="config/read":
        answer={"config":{"model_context_window":500000}}
    elif method=="thread/inject_items":
        assert call["params"]["threadId"]==thread
        time.sleep(.55)
        if state.exists():
            document=json.loads(state.read_text())
            assert document["interactions"]==2
            assert "fictional-history-proof-21" not in json.dumps(call["params"]["items"])
            document["items"].extend(call["params"]["items"])
            document["injections"]+=1
        else:
            document={"items":call["params"]["items"],"injections":1,"interactions":0}
        state.write_text(json.dumps(document))
        answer={}
    else:
        raise AssertionError(method)
    print(json.dumps({"id":call["id"],"result":answer}),flush=True)
'''


# Keep test framework startup out of this fresh, timed process. The timer
# still covers Python startup, all product imports and real progress output.
@contextlib.contextmanager
def temporary(obj, name, value):
    original = getattr(obj, name)
    try:
        setattr(obj, name, value)
        yield
    finally:
        setattr(obj, name, original)


@contextlib.contextmanager
def isolated_environment(local):
    original = os.environ.copy()
    try:
        os.environ.update(CODEXP_HOME=str(local), CODEXP_CLAUDE_COMMAND="")
        yield
    finally:
        os.environ.clear()
        os.environ.update(original)


def child():
    base=Path(os.environ["CODEXP_PTY_FIXTURE"])
    profile=base/".isolated-claude-fixture"
    group=profile/"projects"/"-parent"
    local=base/"state"
    selected=group/f"{SID}.jsonl"
    archive=MemoryArchive()
    actual=h.find_source
    actual_stat=Path.stat
    report=None
    abort=os.environ.get("CODEXP_PTY_ABORT")=="1"
    def load(source, path, sid, progress=None, *, binding=None):
        nonlocal report
        assert source==selected and sid==SID
        with h.source_file(source,sid,profile) as (file,inode):
            if abort:
                progress.stage("Processing history")
                time.sleep(2)
            if report:
                prefix=h.hash_prefix(file,report["checkpoint"],progress,"Verifying the archived prefix")
                assert prefix.hexdigest()==report["sha256"]
                if inode.st_size==report["checkpoint"]:
                    return report
            else:
                prefix=None
            report=h.parse_source(file,inode.st_size,archive,sid,binding=binding,progress=progress,prior=report,raw=prefix)
            return report
    def stat_without_database(path,*args,**kwargs):
        if path.name=="history.sqlite3":
            return SimpleNamespace(st_size=0)  # Simulated archive byte count.
        return actual_stat(path,*args,**kwargs)
    with (temporary(sqlite3, "connect", fail_database),
          temporary(c, "configure", lambda **kw: None),
          temporary(h, "PROFILE", profile),
          temporary(h, "ROOT", local),
          temporary(h, "find_source", lambda sid: actual(sid, profile)),
          temporary(h, "ingest", load),
          temporary(h, "read_archive", lambda *_: contextlib.nullcontext(archive)),
          temporary(c, "codex_home", lambda *_: base/"codex-state"),
          temporary(c, "cached_window", lambda *_: None),
          temporary(c, "worktrees", lambda *a, **kw: (base, [])),
          temporary(Path, "stat", stat_without_database),
          isolated_environment(local),
          temporary(sys, "argv", ["codexp","--from-claude",SID,"--max","--timings","--verbose"])):
        first=c.main()
        if first or abort:
            return first
        assert c.main(["--from-claude",SID,"--offer-return"])==0
        local_binding=local/"sessions"/SID/"binding.json"
        unconfigured=json.loads(local_binding.read_text())["return_pending"]["receipt"]
        with contextlib.redirect_stdout(io.StringIO()) as shell, contextlib.redirect_stderr(io.StringIO()):
            assert c.main(["--to-claude",THREAD,"--claude-command","fictional-profile",
                           "--codex-command","team-codex"])==0
        binding=json.loads(local_binding.read_text())
        assert binding["claude_command"]=="fictional-profile" and binding["codex_command"]=="team-codex"
        received=binding["return_pending"]["receipt"]
        assert received==unconfigured
        with contextlib.redirect_stdout(io.StringIO()) as saved, contextlib.redirect_stderr(io.StringIO()):
            assert c.main(["--to-claude",THREAD])==0
        assert saved.getvalue()==shell.getvalue()
        command=shell.getvalue()
        assert "fictional-profile --resume" in command
        assert SID in command and received in command and "synthetic-codex-decision-63" not in command
        prompt=bridge.prompt(SID,received)
        payload={"hook_event_name":"UserPromptSubmit","session_id":SID,
                 "transcript_path":str(selected),"prompt":prompt,
                 "prompt_id":"fixture-recovery"}
        with temporary(sys,"stdin",io.StringIO(json.dumps(payload))), contextlib.redirect_stdout(io.StringIO()) as out:
            assert c.main(["_return-hook"])==0
        message=json.loads(out.getvalue())["hookSpecificOutput"]["additionalContext"]
        assert "synthetic-codex-decision-63" in message and SENTINEL not in message
        review = message.rsplit("first line: ", 1)[-1]
        assert review.startswith(bridge.review_marker(received) + " ")
        reply = review + "\nsynthetic-codex-decision-63"
        completed = dict(payload, hook_event_name="Stop", last_assistant_message=reply)
        with temporary(sys,"stdin",io.StringIO(json.dumps(completed))):
            assert c.main(["_return-stop"])==0
        with selected.open("ab") as file:
            file.write(line(row(SID,"receipt","user",prompt,"b")))
            file.write(line(row(SID,"review","assistant",reply,"receipt")))
            file.write(line(row(SID,"delta","user","fictional-delta-42 test evidence","review")))
        assert c.main()==0
        with contextlib.redirect_stderr(io.StringIO()) as status:
            assert c.main(["--to-claude",THREAD])==0
            assert "No new eligible" in status.getvalue()
        print("Mock bidirectional handoff delivered and deduplicated.",flush=True)
        return 0


def collect(root,abort=False):
    master,slave=pty.openpty()
    fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack("HHHH",22,40,0,0))
    env={**os.environ,"TERM":"xterm","NO_COLOR":"1","CODEXP_PTY_FIXTURE":str(root),
         "PATH":str(root/"bin")+os.pathsep+os.environ.get("PATH",""),
         "CODEXP_PTY_ABORT":"1" if abort else "0"}
    started=time.perf_counter()
    first=None
    resized=False
    interrupted=False
    output=bytearray()
    process=subprocess.Popen([sys.executable,"-I","-B",__file__,"--child"],stdin=slave,stdout=slave,stderr=slave,env=env)
    os.close(slave)
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(master,selectors.EVENT_READ)
            while time.perf_counter()-started<10:
                if not resized and time.perf_counter()-started>.30:
                    fcntl.ioctl(master,termios.TIOCSWINSZ,struct.pack("HHHH",26,94,0,0))
                    resized=True
                for _,_ in selector.select(.05):
                    try:
                        data=os.read(master,65536)
                    except OSError as exc:
                        if exc.errno!=errno.EIO: raise
                        data=b""
                    if not data:
                        break
                    if first is None and b"Transfer" in output+data:
                        first=time.perf_counter()-started
                    output.extend(data)
                    if abort and not interrupted and b"Processing history" in output:
                        process.send_signal(signal.SIGINT)
                        interrupted=True
                if process.poll() is not None:
                    break
        assert process.wait(timeout=2)==(130 if abort else 0), output.decode("utf-8","replace")
    except BaseException:
        if process.poll() is None:
            process.terminate()
            try: process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        raise
    finally:
        os.close(master)
    return bytes(output),first,resized


def fixture(abort):
    with tempfile.TemporaryDirectory(prefix="codexp-pty-mock-") as directory:
        root=Path(directory).resolve()
        group=root/".isolated-claude-fixture"/"projects"/"-parent"
        group.mkdir(parents=True)
        (group/f"{SID}.jsonl").write_bytes(
            line(row(SID,"a","user",SENTINEL))+
            line(row(SID,"b","assistant","fixture decision","a")))
        (group/f"{OTHER}.jsonl").write_bytes(line(row(OTHER,"other","user","other-fictional-thread")))
        (root/"state").mkdir(mode=0o700)
        (root/"bin").mkdir()
        binary=root/"bin"/"codex"
        binary.write_text("#!"+sys.executable+"\n"+FAKE)
        binary.chmod(0o700)
        (root/"bin"/"team-codex").symlink_to(binary)
        output,first,resized=collect(root,abort=abort)
        phase = "cancellation" if abort else "transfer"
        print(f"PTY {phase} first progress (seconds) = {first!r}", file=sys.stderr, flush=True)
        assert first is not None and first < 1.0, first
        if abort:
            assert b"Interrupted during Processing history" in output
            assert b"\x1b[?25h" in output
            assert not (root/"simulated-thread.json").exists()
            return {"interrupted":True,"cursor_restored":True,"no_context_committed":True}
        assert resized
        assert b"Performance breakdown" in output
        assert output.count(b"Mock Codex TUI ready with selected evidence.")==3
        state=json.loads((root/"simulated-thread.json").read_text())
        assert state["injections"]==2 and state["interactions"]==3
        assert state["launchers"]==["codex","codex","team-codex"]
        assert b"Injecting the prepared context" in output
        assert b"\\x1b[?25l".decode("unicode_escape").encode() in output
        assert b"\\x1b[?25h".decode("unicode_escape").encode() in output
        assert b"\\x1b[32m".decode("unicode_escape").encode() not in output
        assert SENTINEL.encode() not in output
        assert b"Mock bidirectional handoff delivered and deduplicated." in output
        assert b"Return prepared. Configure your existing Claude alias" in output
        assert b"synthetic-codex-decision-63" not in output
        assert state["turns"][0]["items"][1]["text"] == "synthetic-codex-decision-63"
        assert all("synthetic-codex-decision-63" not in json.dumps(item) for item in state["items"])
        assert not list(root.rglob("*.sqlite3"))
        return {"first_progress_seconds":round(first,4),"narrow_then_resized":True,
                          "no_color":True,"stdout_never_shows_fixture_evidence":True,
                          "native_inference":False,"stdio_server":"mock","interactive_tui":"mock under actual PTY",
                          "evidence_persisted_in_synthetic_json":True,"reopens":3,"context_injections":2,
                          "prior_codex_interactions_preserved":True,"reverse_hook_delivery":True,
                          "command_preferences_reused":True,"receipt_available_without_alias":True,
                          "round_trip_without_echo":True}


if __name__=="__main__":
    if "--child" in sys.argv:
        raise SystemExit(child())
    print(json.dumps({"transfer":fixture(False),"cancellation":fixture(True)}))
