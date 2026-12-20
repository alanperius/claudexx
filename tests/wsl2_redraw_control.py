"""Exercise native Codex PTY repaint without submitting another fixture command."""

import fcntl
import json
import struct
import termios
import time

import pyte


def observations(path):
    if not path.is_file():
        return []
    with path.open("rb") as file:
        return [json.loads(line) for line in file.read(32768).splitlines(keepends=True)
                if line.endswith(b"\n")]


def quiet(terminal, deadline=2):
    end = time.monotonic() + deadline
    last_change = time.monotonic()
    while time.monotonic() < end:
        size = len(terminal.output)
        terminal.drain()
        if len(terminal.output) != size:
            last_change = time.monotonic()
        elif time.monotonic() - last_change >= 0.3:
            return True
    return False


def old_wait_matches(terminal, value, offset):
    try:
        terminal.wait(value, after=offset, timeout=1)
    except AssertionError:
        return False
    return True


def resize_only(terminal, expected):
    original = fcntl.ioctl(terminal.fd, termios.TIOCGWINSZ, bytes(8))
    lines, columns, width, height = struct.unpack("HHHH", original)
    new_lines, new_columns = lines - 3, columns - 8
    assert new_lines > 16 and new_columns > 80
    screen = pyte.Screen(columns, lines)
    stream = pyte.ByteStream(screen)
    stream.feed(bytes(terminal.output))
    previous_visible = tuple(text.decode() in "\n".join(screen.display) for text in expected)
    screen.resize(lines=new_lines, columns=new_columns)
    resized_without_repaint = tuple(screen.display)
    offset = len(terminal.output)
    try:
        fcntl.ioctl(terminal.fd, termios.TIOCSWINSZ, struct.pack("HHHH", new_lines, new_columns, width, height))
        matches = [old_wait_matches(terminal, text, offset) for text in expected]
        repaint = bytes(terminal.output[offset:])
    finally:
        fcntl.ioctl(terminal.fd, termios.TIOCSWINSZ, original)
    stream.feed(repaint)
    return {"old_predicates": matches, "previous_visible": previous_visible, "repaint_bytes": len(repaint),
            "repaint_changed_cells": b"\x1b[" in repaint and tuple(screen.display) != resized_without_repaint}


def observe_redraw(terminal, binding, board, thread, sid, providers, scope):
    logs = board.parent / "hook-observations"
    prior = observations(logs / "codex-1.jsonl")
    expected = (f"claude --resume {sid}".encode(), b"Claude already open?")
    state_before = binding.read_bytes()
    clipboard_before = board.read_bytes()
    anthropic, openai = providers
    model_requests = (len(anthropic.captured), len(openai.received))
    was_quiet = quiet(terminal)
    positive_witness = any(row.get("stage") == "input" and row.get("submit_event") and row.get("return_command")
                           and row.get("session_matches") for row in prior)
    with scope(board, thread, 0):
        repaint = resize_only(terminal, expected)
        quiet_after = quiet(terminal)
    probe_events = observations(logs / "codex-0.jsonl")
    unchanged = {"binding": state_before == binding.read_bytes(), "clipboard": clipboard_before == board.read_bytes(),
                 "providers": model_requests == (len(anthropic.captured), len(openai.received)),
                 "hook_events": not probe_events}
    if not all(unchanged.values()):
        verdict = "unexpected_state_change"
    elif not was_quiet or not quiet_after or not positive_witness or not repaint["repaint_changed_cells"]:
        verdict = "inconclusive"
    elif all(repaint["old_predicates"]):
        verdict = "old_wait_accepted_repaint"
    else:
        verdict = "old_wait_rejected_this_repaint"
    print("WSL2 isolated Codex redraw: " + json.dumps({**repaint, "was_quiet": was_quiet,
          "quiet_after": quiet_after, "positive_witness": positive_witness, "unchanged": unchanged, "verdict": verdict}, sort_keys=True), flush=True)
    assert all(unchanged.values()), "The resize-only fixture changed transfer state or observed a hook"
