"""Prove that redraw cannot let the paired fixture submit a stale transfer."""

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import native_agent_pair as pair
from native_codex_plugin import Terminal


class RedrawTerminal(Terminal):
    def __init__(self, provider, sid):
        self.output = bytearray()
        self.provider = provider
        self.sid = sid
        self.update = None
        self.redrawing = False

    def drain(self):
        if self.redrawing:
            self.output.extend(f"\x1b[2J\x1b[H$claudexx:to-claude\nclaude --resume {self.sid}\nClaude already open?".encode())

    def send(self, value):
        if value.startswith(b"\x1b[200~"):
            self.update = value[len(b"\x1b[200~"):-len(b"\x1b[201~")].decode()
            self.output.extend(value)
        elif value == b"\r" and not self.redrawing:
            self.provider.received.append({"fixture": self.update, "earlier": pair.SEED})
            self.output.extend(b"state=done:app=codex")

    def prompt(self, command):
        assert command == "$to-claude"
        self.redrawing = True


def state(receipt, next_prompt, resume, thread="fixture-thread"):
    return {"thread_id": thread, "return_pending": {"receipt": receipt},
            "next_prompt_receipt": next_prompt, "resume_receipt": resume}


def check_stale_redraw(root, put, binding):
    put(state("old", "old", "old"))
    openai = SimpleNamespace(received=[])
    anthropic = SimpleNamespace(captured=[])
    sid = "fixture-source"
    terminal = RedrawTerminal(openai, sid)
    board = root / "clipboard"
    board.write_text(f"claude --resume {sid}")
    guard = pair.wait_for_armed_receipt
    def unexpected_claude_prompt(*args):
        raise AssertionError("A stale redraw released an ordinary Claude prompt.")
    claude = SimpleNamespace(submit=unexpected_claude_prompt)
    with patch.object(pair, "wait_for_armed_receipt", side_effect=lambda *args: guard(*args, timeout=0)) as invoked:
        try:
            pair.exercise_rounds(claude, terminal, anthropic, openai, binding, board, sid, "fixture-thread", 1)
        except AssertionError as error:
            assert str(error) == "The current transfer did not publish a fresh receipt with both selectors.", str(error)
        else:
            raise AssertionError("The stale transfer was accepted.")
    assert invoked.call_count == 1 and terminal.redrawing
    assert len(openai.received) == 1 and not anthropic.captured


def main():
    with tempfile.TemporaryDirectory(prefix="cx-fresh-receipt-control-") as name:
        root = Path(name)
        binding = root / "binding.json"
        def put(value):
            binding.write_text(json.dumps(value))
        check_stale_redraw(root, put, binding)
        seen = []
        pending = iter((state("new", "new", "old"), state("new", "old", "new"), state("new", "new", "new")))
        def advance():
            step = next(pending)
            seen.append(step)
            put(step)
        assert pair.wait_for_armed_receipt(binding, "old", "fixture-thread", advance) == "new"
        assert len(seen) == 3
        put(state("new", "new", "new", "other-thread"))
        try:
            pair.wait_for_armed_receipt(binding, "old", "fixture-thread", advance)
        except AssertionError as error:
            assert str(error) == "The paired fixture binding moved to a different Codex thread."
        else:
            raise AssertionError("A receipt from a different thread was accepted.")
    print("Fresh receipt control passed: stale terminal redraw cannot release Claude; both selectors and linked thread required.",
          flush=True)


if __name__ == "__main__":
    main()
