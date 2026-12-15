"""Shared terminal and payload checks for native Claude/Codex round trips."""

from datetime import datetime, timezone
import json
import re
import time
import uuid

SEED = "The fictional project uses short module names."


class ClaudeConsole:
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


def codex_turn(terminal, provider, prompt, marker):
    offset, before = len(terminal.output), len(provider.received)
    terminal.send(b"\x1b[200~" + prompt.encode() + b"\x1b[201~")
    terminal.wait(marker.encode(), after=offset)
    terminal.send(b"\r")
    deadline = time.monotonic() + 16
    while time.monotonic() < deadline:
        terminal.drain()
        matching = [payload for payload in provider.received[before:] if marker in json.dumps(payload)]
        if matching:
            request, = matching
            terminal.wait(b"state=done:app=codex", after=offset)
            return request
    raise AssertionError("Codex did not send the submitted fixture update")


def exercise_rounds(claude, codex_tui, anthropic, openai, binding, read_clipboard, sid, thread, rounds, *, progress=print):
    earlier_markers = []
    forward = None
    for number in range(1, rounds + 1):
        progress(f"Running synthetic round trip {number} of {rounds}")
        marker = f"Codex-cycle-{number}-{uuid.uuid4().hex[:24]}"
        request = codex_turn(codex_tui, openai, f"Synthetic update: {marker}", marker)
        forwarded = json.dumps(request)
        assert forwarded.count(forward or SEED) == 1

        counts = len(openai.received), len(anthropic.captured)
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
            assert read_clipboard() == command
        else:
            claude.submit("/to-claude")
            claude.wait_screen(lambda view: "Updates ready for your next message" in view, "Pull")
        assert counts == (len(openai.received), len(anthropic.captured))
        state = json.loads(binding.read_bytes())
        receipt = state["return_pending"]["receipt"]
        assert receipt == state["next_prompt_receipt"] == state["resume_receipt"]

        question = f"Native Claude fixture question {number}. What changed?"
        claude.submit(question)
        try:
            claude.wait_screen(lambda view: marker in view and claude.ready(view), "marker recovery")
        except AssertionError:
            matching = [item for item in anthropic.captured[counts[1]:] if question in json.dumps(item)]
            copies = sum(text.count(marker) for item in matching for text in text_blocks(item))
            progress(f"Marker recovery timeout: {len(matching)} matching requests, {copies} evidence copies")
            raise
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
    final_marker = f"Final-check-{uuid.uuid4().hex[:24]}"
    request = codex_turn(codex_tui, openai, f"Verify the final fictional decision: {final_marker}", final_marker)
    assert json.dumps(request).count(forward) == 1
    progress(f"{rounds} native Push/Pull round trips passed with loopback providers")
