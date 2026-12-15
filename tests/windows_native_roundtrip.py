"""Round-trip the official Windows CLIs in a private desktop with local providers."""

import ctypes
import json
from pathlib import Path

from codexp_cli import windows_clipboard as clipboard
from native_console_fixture import exercise_rounds, fixture_transcript
from windows_native_console import ReturnCommandNotDisplayed, WindowsClaude, WindowsTerminal


def isolated_clipboard():
    if not clipboard.open_clipboard(None):
        raise AssertionError("Cannot read the clipboard of the isolated Windows desktop.")
    try:
        handle = clipboard.get_data(clipboard.CF_UNICODETEXT)
        size = clipboard.size(handle) if handle else 0
        if not (2 <= size <= 4096):
            raise AssertionError("Unexpected text size in the isolated Windows clipboard.")
        location = clipboard.lock(handle)
        if not location:
            raise AssertionError("Cannot lock the isolated clipboard data.")
        try:
            return ctypes.wstring_at(location, size // 2).partition("\0")[0].encode("utf-8")
        finally:
            clipboard.unlock(handle)
    finally:
        clipboard.close_clipboard()


def start_round_trips(claude, codex, work, workspace, env, server, anthropic, openai, rounds, progress):
    profile = Path(env["CLAUDE_CONFIG_DIR"])
    (profile / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True, "theme": "dark"}), encoding="utf-8")
    sid, source = fixture_transcript(profile, workspace, "2.1.347")
    progress("Opening the official Claude TUI in the disposable profile")
    with WindowsClaude([str(claude), "--resume", str(source), "--model", "haiku", "--effort", "low", "--tools", ""],
                        workspace, env) as claude_terminal:
        claude_terminal.approve_fixture_workspace()
        claude_terminal.submit("/to-codex --claude-alias claude")
        claude_terminal.wait_screen(lambda view: "Direction: Claude" in view and "codex resume" in view, "first transfer")
        binding, = (work / "bridge").rglob("binding.json")
        thread = json.loads(binding.read_bytes())["thread_id"]
        assert isolated_clipboard() == f"codex resume {thread}".encode()
        assert not openai.received and not anthropic.captured
        server.request("thread/name/set", {"threadId": thread, "name": "Claudexx synthetic fixture"})
        progress("Opening Codex on the already prepared native thread")
        with WindowsTerminal([str(codex), "--remote", "unix://", "resume", thread, "--no-alt-screen"],
                             workspace, env) as codex_terminal:
            codex_terminal.wait(b"1 hook is new or changed")
            codex_terminal.wait(b"id=startup/hooks")
            codex_terminal.send(b"\x1b[B\r")
            codex_terminal.wait(b"state=idle:app=codex")
            try:
                exercise_rounds(claude_terminal, codex_terminal, anthropic, openai, binding, isolated_clipboard,
                                sid, thread, rounds, progress=progress)
            except ReturnCommandNotDisplayed as exc:
                progress("Return indicators: " + (", ".join(exc.indicators) or "none"))
                raise
