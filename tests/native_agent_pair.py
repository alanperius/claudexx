"""Opt-in native Claude and Codex CLI round trips with loopback providers.

Run inside a network-isolated Linux fixture with pinned agent binaries and
the pure Python pyte and wcwidth test dependencies on PYTHONPATH.
"""

import argparse
from datetime import datetime, timezone
import errno
import fcntl
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import uuid

import pyte

from codexp_cli import codexp
from native_codex import FixtureProvider, ThreadingHTTPServer, native_environment
from native_codex_plugin import Terminal


ROOT = Path(__file__).resolve().parents[1]
SEED = "The fictional project uses short module names."


class ClaudeProvider(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send_data(self, payload, content_type="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        self.send_data(b"{}")

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not self.path.startswith("/v1/messages") or "count_tokens" in self.path:
            self.send_data(b'{"input_tokens":100}')
            return
        self.server.captured.append(data)
        messages = json.dumps(data.get("messages", []))
        prompts = re.findall(
            r"Native Claude fixture question (\d+)|New decision: (Claude-new-\d+-[a-f0-9]{24})|Independent follow up (\d+)",
            messages,
        )
        question, decision, _ = prompts[-1] if prompts else ("", "", "")
        text = f"Mock independent reply {decision.split('-')[2]}." if decision else "Mock reply."
        if question:
            markers = re.findall(fr"Codex-cycle-{question}-[a-f0-9]{{24}}", messages)
            if markers:
                text = markers[-1]
        message = {
            "id": "msg_" + uuid.uuid4().hex,
            "type": "message",
            "role": "assistant",
            "content": [],
            "model": data["model"],
            "stop_reason": None,
            "usage": {"input_tokens": 10, "output_tokens": 1},
        }
        events = [
            ("message_start", {"message": message}),
            ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
            ("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": text}}),
            ("content_block_stop", {"index": 0}),
            ("message_delta", {"delta": {"stop_reason": "end_turn", "stop_sequence": None},
                               "usage": {"output_tokens": 8}}),
            ("message_stop", {}),
        ]
        if not data.get("stream"):
            message.update(content=[{"type": "text", "text": text}], stop_reason="end_turn")
            self.send_data(json.dumps(message).encode())
            return
        payload = "".join(f"event: {event}\ndata: {json.dumps(dict(value, type=event))}\n\n"
                          for event, value in events)
        self.send_data(payload.encode(), "text/event-stream")


class ClaudeTerminal(Terminal):
    def __init__(self, binary, transcript, cwd, env):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(cwd)
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 42, 142, 0, 0))
            os.execve(binary, [binary, "--resume", str(transcript),
                               "--model", "haiku", "--effort", "low", "--tools", ""], env)
        self.screen = pyte.Screen(142, 42)
        self.stream = pyte.ByteStream(self.screen)

    def drain(self):
        if select.select([self.fd], [], [], 0.1)[0]:
            try:
                data = os.read(self.fd, 65536)
            except OSError as exc:
                if exc.errno != errno.EIO:
                    raise
            else:
                self.stream.feed(data)

    def wait_screen(self, predicate, label, timeout=18, stable=0):
        deadline = time.monotonic() + timeout
        first_seen = None
        while time.monotonic() < deadline:
            self.drain()
            if predicate("\n".join(line.rstrip() for line in self.screen.display)):
                if first_seen is None:
                    first_seen = time.monotonic()
                if time.monotonic() - first_seen >= stable:
                    return
            else:
                first_seen = None
        raise AssertionError(f"Claude fixture did not reach {label}")

    @staticmethod
    def ready(screen):
        return ("Quick safety check" not in screen
                and any(status in screen for status in ("/effort", "for shortcuts", "for agents", "auto mode on"))
                and bool(re.search(r"^\s*❯\s*$", screen, re.M)))

    def submit(self, text):
        self.wait_screen(self.ready, "ready composer")
        self.send(text.encode())
        self.wait_screen(lambda view: text in view and "Quick safety check" not in view, "visible draft")
        self.send(b"\r")

    def approve_fixture_workspace(self):
        self.wait_screen(lambda view: "Quick safety check" in view and re.search(r"❯\s*No, exit", view),
                         "workspace dialog", stable=0.5)
        self.send(b"\x1b[B")
        self.wait_screen(lambda view: "Quick safety check" in view and re.search(r"❯\s*Yes, I trust this folder", view),
                         "selected fixture workspace", stable=0.3)
        self.send(b"\r")
        self.wait_screen(lambda view: self.ready(view) or "Do you want to use this API key?" in view,
                         "fixture workspace")
        if "Do you want to use this API key?" in "\n".join(self.screen.display):
            self.send(b"\x1b[A")
            self.wait_screen(lambda view: "Do you want to use this API key?" in view
                             and re.search(r"❯\s*Yes", view), "selected placeholder key", stable=0.3)
            self.send(b"\r")
        self.wait_screen(self.ready, "Claude editor")


def fixture_transcript(root, cwd, version):
    sid, initial = str(uuid.uuid4()), str(uuid.uuid4())
    project = root / "projects" / re.sub(r"[^a-zA-Z0-9]", "-", str(cwd))
    project.mkdir(parents=True)
    file = project / f"{sid}.jsonl"
    record = {"sessionId": sid, "cwd": str(cwd), "version": version,
              "timestamp": datetime.now(timezone.utc).isoformat(), "isSidechain": False}
    user = dict(record, uuid=initial, parentUuid=None, type="user",
                message={"role": "user", "content": SEED})
    assistant = dict(record, uuid=str(uuid.uuid4()), parentUuid=initial, type="assistant",
                     message={"role": "assistant", "model": "claude-haiku-5-5",
                              "content": [{"type": "text", "text": "Acknowledged for testing."}]})
    file.write_text("".join(json.dumps(value) + "\n" for value in (user, assistant)), encoding="utf-8")
    return sid, file


def text_blocks(request):
    return [part["text"] for message in request["messages"] for part in message["content"]
            if isinstance(part, dict) and part.get("type") == "text"
            and "[codexp:codex-evidence:v2]" in part.get("text", "")]


def start_clis(claude, codex, root, providers, rounds):
    anthropic, openai = providers
    env, workspace, native = native_environment(root, codex, openai.server_port)
    profile = root / "claude-fixture"
    profile.mkdir(mode=0o700)
    env.update(CLAUDE_CONFIG_DIR=str(profile), CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
               DISABLE_AUTOUPDATER="1", CLAUDE_CODE_DISABLE_THINKING="1",
               ANTHROPIC_API_KEY="fixture-not-a-credential",
               ANTHROPIC_BASE_URL=f"http://127.0.0.1:{anthropic.server_port}",
               SHELL="/bin/bash", DISPLAY=":synthetic-fixture")
    (profile / "settings.json").write_text(json.dumps({"syncClaudeAiPlugins": False, "syncClaudeAiSkills": False}))
    (profile / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True, "theme": "dark"}))
    sid, source = fixture_transcript(profile, workspace, "2.1.347")
    clipboard = root / "xclip"
    clipboard.write_text('#!/bin/sh\n'
                         'test "$1" = -selection && test "$2" = clipboard || exit 1\n'
                         'case "$3" in -in) cat > "$FIXTURE_CLIPBOARD" ;; '
                         '-out) cat "$FIXTURE_CLIPBOARD" ;; *) exit 1 ;; esac\n')
    clipboard.chmod(0o700)
    board = root / "clipboard"
    env.update(FIXTURE_CLIPBOARD=str(board),
               PATH=os.pathsep.join((str(root), str(Path(claude).parent), str(Path(sys.executable).parent), env["PATH"])))
    for binary, action, name in (
        (claude, "install", "claudexx@claudexx-marketplace"),
        (codex, "add", "claudexx@claudexx-local"),
    ):
        for args in (("marketplace", "add", str(ROOT)), (action, name)):
            subprocess.run([binary, "plugin", *args], env=env, cwd=workspace, check=True, capture_output=True, timeout=20)
    try:
        with ClaudeTerminal(claude, source, workspace, env) as claude_terminal:
            claude_terminal.approve_fixture_workspace()
            claude_terminal.submit("/to-codex --no-copy --claude-alias claude")
            claude_terminal.wait_screen(lambda view: "Direction: Claude" in view and "codex resume" in view,
                                        "first transfer")
            binding, = (root / "bridge-state").rglob("binding.json")
            thread = json.loads(binding.read_bytes())["thread_id"]
            assert not openai.received
            with codexp.AppServer(codex, workspace, env) as server:
                server.request("thread/name/set", {"threadId": thread, "name": "Claudexx synthetic fixture"})
            with Terminal(codex, thread, workspace, env) as codex_terminal:
                codex_terminal.wait(b"1 hook is new or changed")
                codex_terminal.wait(b"id=startup/hooks")
                codex_terminal.send(b"\x1b[B\r")
                codex_terminal.wait(b"state=idle:app=codex")
                exercise_rounds(claude_terminal, codex_terminal, anthropic, openai, binding, board, sid, thread, rounds)
    finally:
        if (native / "app-server-control/app-server-control.sock").is_socket():
            subprocess.run([codex, "app-server", "daemon", "stop"], env=env, cwd=workspace,
                           capture_output=True, timeout=15, check=True)


def wait_for_armed_receipt(binding, previous, thread, drain, timeout=16):
    """Keep old terminal output from standing in for a newly armed transfer."""
    deadline = time.monotonic() + timeout
    while True:
        state = json.loads(binding.read_bytes())
        if state.get("thread_id") != thread:
            raise AssertionError("The paired fixture binding moved to a different Codex thread.")
        receipt = (state.get("return_pending") or {}).get("receipt")
        if receipt and receipt != previous and receipt == state.get("next_prompt_receipt") == state.get("resume_receipt"):
            return receipt
        if time.monotonic() >= deadline:
            raise AssertionError("The current transfer did not publish a fresh receipt with both selectors.")
        drain()


def exercise_rounds(claude, codex_tui, anthropic, openai, binding, board, sid, thread, rounds):
    earlier_markers = []
    forward = None
    for number in range(1, rounds + 1):
        marker = f"Codex-cycle-{number}-{uuid.uuid4().hex[:24]}"
        offset = len(codex_tui.output)
        before = len(openai.received)
        codex_tui.send(b"\x1b[200~" + f"Synthetic update: {marker}".encode() + b"\x1b[201~")
        codex_tui.wait(marker.encode(), after=offset)
        codex_tui.send(b"\r")
        deadline = time.monotonic() + 16
        matching = []
        while time.monotonic() < deadline:
            codex_tui.drain()
            matching = [payload for payload in openai.received[before:] if marker in json.dumps(payload)]
            if matching:
                break
        assert matching, "Codex did not send the submitted fixture update"
        codex_tui.wait(b"state=done:app=codex", after=offset)
        request, = matching
        forwarded = json.dumps(request)
        assert forwarded.count(forward or SEED) == 1

        counts = len(openai.received), len(anthropic.captured)
        before_transfer = json.loads(binding.read_bytes())
        previous_receipt = (before_transfer.get("return_pending") or {}).get("receipt")
        if number % 2:
            offset = len(codex_tui.output)
            codex_tui.prompt("$to-claude")
            codex_tui.wait(b"$claudexx:to-claude", after=offset)
            codex_tui.send(b"\r")
            command = f"claude --resume {sid}".encode()
            codex_tui.wait(command, after=offset)
            codex_tui.wait(b"Claude already open?", after=offset)
            result = codex_tui.output[offset:]
            assert b"Codexp return receipt" not in result
            assert board.read_bytes() == command
        else:
            claude.submit("/to-claude")
            claude.wait_screen(lambda view: "Updates ready for your next message" in view, "Pull")
        # These screen checks validate presentation. Only the binding proves freshness.
        terminal = codex_tui if number % 2 else claude
        receipt = wait_for_armed_receipt(binding, previous_receipt, thread, terminal.drain)
        assert counts == (len(openai.received), len(anthropic.captured))

        question = f"Native Claude fixture question {number}. What changed?"
        claude.submit(question)
        claude.wait_screen(lambda view: marker in view and claude.ready(view), "marker recovery")
        request, = [item for item in anthropic.captured[counts[1]:] if question in json.dumps(item)]
        assert sum(text.count(marker) for text in text_blocks(request)) == 1
        assert "return_checkpoint" not in json.loads(binding.read_bytes())

        previous_requests = len(anthropic.captured)
        claude.submit(f"Independent follow up {number}.")
        claude.wait_screen(lambda view: "Mock reply." in view and claude.ready(view), "ordinary follow-up")
        assert len(anthropic.captured) == previous_requests + 1
        assert all(marker not in text for text in text_blocks(anthropic.captured[-1]))
        packet = json.loads((binding.parent / f"{receipt}.return.json").read_bytes())
        assert all(previous in json.dumps(packet["records"]) for previous in earlier_markers)
        earlier_markers.append(marker)

        forward = f"Claude-new-{number}-{uuid.uuid4().hex[:24]}"
        claude.submit(f"New decision: {forward}")
        claude.wait_screen(lambda view: f"Mock independent reply {number}." in view and claude.ready(view),
                           "independent Claude decision")
        delivered = json.loads(binding.read_bytes())["delivered"]
        claude.submit("/to-codex --no-copy")
        claude.wait_screen(lambda view: "Transfer: Incremental" in view
                           and json.loads(binding.read_bytes())["delivered"] != delivered, "incremental transfer")
        assert json.loads(binding.read_bytes())["thread_id"] == thread
    print(f"{rounds} native Push/Pull round trips passed with loopback providers")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--claude", required=True, help="Absolute path of the pinned Claude Code binary")
    args = parser.parse_args()
    claude = Path(args.claude).resolve(strict=True)
    codex = shutil.which("codex")
    if not codex or not 1 <= args.rounds <= 10:
        parser.error("Provide the native Codex CLI and one to ten fixture rounds")
    with (tempfile.TemporaryDirectory(prefix="claudexx-pair-") as directory,
          ThreadingHTTPServer(("127.0.0.1", 0), ClaudeProvider) as anthropic,
          ThreadingHTTPServer(("127.0.0.1", 0), FixtureProvider) as openai):
        anthropic.captured, openai.received = [], []
        for server in (anthropic, openai):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            start_clis(str(claude), codex, Path(directory).resolve(), (anthropic, openai), args.rounds)
        finally:
            anthropic.shutdown()
            openai.shutdown()


if __name__ == "__main__":
    main()
