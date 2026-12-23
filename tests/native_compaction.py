"""Opt in inside a disposable, offline fixture. Real CLI commands, only local model doubles."""
import json
import pyte
from native_codex_plugin import Terminal
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import threading
import time
import uuid

from codexp_cli import codexp, history
from native_agent_pair import ClaudeProvider, ClaudeTerminal, fixture_transcript, text_blocks
from native_codex import complete_turn, FixtureProvider, native_environment, ThreadingHTTPServer


def push_after_compact(root, codex, env, workspace, binding, tid, provider):
    # This fixture does not touch the host daemon or system clipboard.
    wrapper = root / "embedded"
    wrapper.write_text('#!/bin/sh\nexec codex --no-daemon "$@"\n')
    wrapper.chmod(0o700)
    before = len(provider.received)
    saved = binding.read_bytes()
    with Terminal(str(wrapper), tid, workspace, env) as tui:
        tui.wait(b"1 hook is new or changed", timeout=35)
        tui.wait(b"id=startup/hooks")
        tui.send(b"\x1b[B\r")
        tui.wait(b"state=idle:app=codex")
        screen = pyte.Screen(132, 40)
        decoder = pyte.ByteStream(screen)
        pos = 0
        for flag, text in (("--preview", b"No context transferred"), ("--no-copy", b"Claude already open?")):
            msg = "$claudexx:to-claude " + flag
            offset = len(tui.output)
            tui.send(b"\x1b[200~" + msg.encode() + b"\x1b[201~")
            ready, deadline = 0, time.monotonic() + 10
            while time.monotonic() < deadline and ready < 2:
                tui.drain()
                decoder.feed(bytes(tui.output[pos:]))
                pos = len(tui.output)
                lines = screen.display
                x, y = screen.cursor.x, screen.cursor.y
                assert not any(w in " ".join(lines).lower() for w in
                               ("enter to select", "esc to cancel", "permission required"))
                aligned = lines[y][:x].lstrip(" ") == "› " + msg and not lines[y][x:].strip(" ")
                ready = ready + 1 if aligned and msg.encode() in tui.output[offset:] else 0
            assert ready == 2 and len(provider.received) == before
            tui.send(b"\r")
            tui.wait(text, after=offset)
            tui.wait(b"state=done:app=codex", after=offset)
            assert len(provider.received) == before
            if flag == "--preview":
                assert binding.read_bytes() == saved
            else:
                state = json.loads(binding.read_bytes())
                assert state["next_prompt_receipt"] != json.loads(saved).get("next_prompt_receipt")
                assert state["next_prompt_receipt"] == state["return_pending"]["receipt"]


def exercise(root, claude, codex, anthropic, openai):
    product = Path(__file__).resolve().parents[1]
    env, workspace, home = native_environment(root, codex, openai.server_port)
    profile = root / "synthetic-claude"
    profile.mkdir(mode=0o700)
    env.update(CLAUDE_CONFIG_DIR=str(profile), CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
               DISABLE_AUTOUPDATER="1", CLAUDE_CODE_DISABLE_THINKING="1",
               ANTHROPIC_API_KEY="fixture-not-a-credential", ANTHROPIC_BASE_URL=f"http://127.0.0.1:{anthropic.server_port}",
               SHELL="/bin/bash", PATH=os.pathsep.join((str(Path(shutil.which("python3")).parent), env["PATH"])))
    (profile / "settings.json").write_text(json.dumps({"syncClaudeAiPlugins": False, "syncClaudeAiSkills": False}))
    (profile / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True, "theme": "dark"}))
    sid, source = fixture_transcript(profile, workspace, "2.1.347")
    seed, foreign = "Decision: use PostgreSQL.", "Decision: use Cassandra."
    events = [json.loads(s) for s in source.read_text().splitlines()]
    events[0]["message"]["content"] = seed
    source.write_text("".join(json.dumps(x) + "\n" for x in events))
    b = str(uuid.uuid4())
    other = source.with_name(b + ".jsonl")
    other.write_text(json.dumps(dict(events[0], sessionId=b, uuid=str(uuid.uuid4()),
                                     message={"role": "user", "content": foreign})) + "\n")
    for args in (("marketplace", "add", str(product)), ("install", "claudexx@claudexx-marketplace")):
        subprocess.run([claude, "plugin", *args], env=env, cwd=workspace, check=True, capture_output=True, timeout=30)
    assert not os.path.lexists(home / "app-server-control/app-server-control.sock")
    for args in (("marketplace", "add", str(product)), ("add", "claudexx@claudexx-local")):
        subprocess.run([codex, "plugin", *args], env=env, cwd=workspace, check=True, capture_output=True, timeout=30)
    print("isolated-new-install", flush=True)
    with ClaudeTerminal(claude, source, workspace, env) as tui:
        tui.approve_fixture_workspace()
        tui.submit("/to-codex --preview")
        tui.wait_screen(lambda v: "No context transferred" in v and tui.ready(v), "offline preview", timeout=35)
        assert not list((root / "bridge-state").rglob("binding.json")) and not openai.received
        tui.submit("/to-codex --no-copy")
        tui.wait_screen(lambda v: "codex resume" in v and tui.ready(v), "first transfer", timeout=40)
        binding, = (root / "bridge-state").rglob("binding.json")
        state = lambda: json.loads(binding.read_bytes())
        initial = state()
        tid = initial["thread_id"]
        assert initial["uuid"] == sid and initial["task_state_v1"]["refs"]["confirmed"] == [1]
        print("first-a-only", flush=True)
        for n in (1, 2, 3):
            marker = f"Codex-cycle-{n}-{uuid.uuid4().hex[:24]}"
            with codexp.AppServer(codex, workspace, env) as server:
                server.request("thread/name/set", {"threadId": tid, "name": "Fixture continuity"})
                resumed = server.request("thread/resume", {"threadId": tid, "excludeTurns": True})
                assert resumed["thread"]["id"] == tid and codexp.active_permissions(resumed) == ":workspace"
                complete_turn(server, tid, "Decision: use " + marker)
            payload = json.dumps(openai.received[-1]["input"])
            assert payload.count(seed) == 1 and foreign not in payload and payload.count(marker) == 1
            if n >= 2:
                assert payload.count(replacement) == 1
            before = len(anthropic.captured)
            saved = binding.read_bytes()
            tui.submit("/to-claude --preview")
            tui.wait_screen(lambda v: "beyond pending" in v and tui.ready(v), "return preview")
            assert binding.read_bytes() == saved and len(anthropic.captured) == before
            if n == 2:
                push_after_compact(root, codex, env, workspace, binding, tid, openai)
            else:
                tui.submit("/to-claude")
                tui.wait_screen(lambda v: "Updates ready" in v and tui.ready(v) and state().get("next_prompt_receipt"),
                                "return")
            rid = state()["next_prompt_receipt"]
            tui.submit(f"Native Claude fixture question {n}. What changed?")
            tui.wait_screen(lambda v: marker in v and tui.ready(v), "receipt delivery")
            request, = [j for j in anthropic.captured[before:] if any(marker in t for t in text_blocks(j))]
            assert sum(t.count(marker) for t in text_blocks(request)) == 1
            assert state()["return_attempt"]["receipt"] == rid
            print("native-push" if n == 2 else "native-pull", n, flush=True)
            if n == 1:
                before = len(anthropic.captured)
                lines = len(source.read_text().splitlines())
                tui.submit("/compact")
                def compacted(view):
                    fresh = source.read_text().splitlines()[lines:]
                    return (len(anthropic.captured) > before and tui.ready(view) and
                            any(json.loads(line).get("subtype") == "compact_boundary" for line in fresh))
                tui.wait_screen(compacted, "native compact boundary", timeout=42, stable=0.4)
                print("native-compact-with-local-provider", flush=True)
                replacement = "Replace PostgreSQL with MySQL."
                before = len(anthropic.captured)
                tui.submit(replacement)
                tui.wait_screen(lambda v: tui.ready(v) and len(anthropic.captured) > before and
                                replacement in source.read_text(), "new decision", stable=0.5)
                tui.submit("/to-codex --no-copy")
                tui.wait_screen(lambda v: "Incremental" in v and tui.ready(v)
                                and state()["revision"] != initial["revision"], "post-compact transfer", timeout=35)
                after = state()
                assert after["thread_id"] == tid and after["uuid"] == sid
                refs = after["task_state_v1"]["refs"]
                assert 1 in refs["superseded"] and len(refs["confirmed"]) == 1
                with history.read_archive(binding.with_name("history.sqlite3")) as db:
                    first = db.execute("SELECT * FROM records WHERE seq=1").fetchone()
                    assert first["lane"] == "before_compaction" and seed in history.row_text(first)
                    assert not db.execute("SELECT 1 FROM records WHERE instr(body,?)", (foreign,)).fetchone()
                print("same-thread-and-old-evidence", flush=True)
    assert not os.path.lexists(home / "app-server-control/app-server-control.sock")
    print("closed", flush=True)


if __name__ == "__main__":
    assert __debug__ and os.environ["CLAUDEXX_ISOLATED_TEST"] == "1"
    directory = Path(sys.argv[1])
    assert directory.resolve(strict=True) == directory and not any(directory.iterdir())
    assert directory.stat().st_uid == os.geteuid() and stat.S_IMODE(directory.stat().st_mode) == 0o700
    with (ThreadingHTTPServer(("127.0.0.1", 0), ClaudeProvider) as first,
          ThreadingHTTPServer(("127.0.0.1", 0), FixtureProvider) as second):
        first.captured, second.received = [], []
        workers = [threading.Thread(target=x.serve_forever) for x in (first, second)]
        for worker in workers:
            worker.start()
        try:
            exercise(directory, sys.argv[2], shutil.which("codex"), first, second)
        finally:
            first.shutdown()
            second.shutdown()
            for worker in workers:
                worker.join(3)
                assert not worker.is_alive()
