"""Round-trip the official Windows CLIs in a private desktop with local providers."""

from contextlib import suppress
import ctypes
import json
from pathlib import Path
import time

from codexp_cli import history
from codexp_cli import windows_clipboard as clipboard
from native_console_fixture import exercise_rounds, fixture_transcript
from windows_native_console import ReturnCommandNotDisplayed, WindowsClaude, WindowsTerminal

HOOK_ERRORS = {
    "access is denied": "access-denied",
    "permission denied": "permission-denied",
    "failed to spawn": "spawn-failed",
    "cannot find the file": "file-not-found",
    "not recognized": "command-not-found",
    "no module named": "missing-module",
    "syntaxerror": "syntax-error",
    "plugin_root": "plugin-root",
    "execution policy": "execution-policy",
    "timed out": "timeout",
    "traceback": "python-error",
    "os error 2": "os-error-2",
    "os error 5": "os-error-5",
}


def report_hook_failure(server, thread, workspace, expected_hook, progress):
    """Run one structured loopback-only probe after the fixture's Codex tab exits."""
    try:
        catalog = server.request("hooks/list", {"cwds": [str(workspace)]}, timeout=5)
        installed = [hook for entry in catalog["data"] for hook in entry["hooks"]
                     if hook["eventName"] == "userPromptSubmit"]
        if (len(installed) != 1 or installed[0].get("trustStatus") != "trusted"
                or installed[0].get("source") != "plugin"
                or Path(installed[0]["sourcePath"]) != expected_hook):
            progress("Diagnostic skipped: expected one trusted fixture submit hook.")
            return
        restored = server.request("thread/resume", {"threadId": thread, "excludeTurns": True}, timeout=6)
        if restored["thread"]["id"] != thread:
            raise AssertionError("Unexpected diagnostic thread")
        result = server.request("turn/start", {"threadId": thread, "input": [
            {"type": "text", "text": "$claudexx:to-claude"},
        ]}, timeout=6)
        turn = result["turn"]["id"]
        early = iter(server.early_events)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            event = next(early, None) or server.receive(deadline)
            data = event.get("params", {})
            if data.get("threadId") != thread:
                continue
            if event.get("method") == "turn/completed" and data.get("turn", {}).get("id") == turn:
                break
            if event.get("method") != "hook/completed" or data.get("turnId") != turn:
                continue
            hook = data.get("run", {})
            if (hook.get("eventName") != "userPromptSubmit" or hook.get("source") != "plugin"
                    or Path(hook.get("sourcePath", "")) != expected_hook):
                continue
            descriptions = [hook.get("statusMessage")] + [entry.get("text") for entry in hook.get("entries", [])]
            details = "\n".join(line[:4096] for line in descriptions if isinstance(line, str)).lower()
            status = hook.get("status")
            state = status if status in ("completed", "failed", "blocked", "stopped") else "unknown"
            causes = [label for text, label in HOOK_ERRORS.items() if text in details]
            progress(f"App Server submit hook status: {state}, classified result: {', '.join(causes) or 'none'}")
            return
        progress("App Server diagnostic did not observe a matching submit hook result.")
    except (history.TransferError, AssertionError, LookupError, TypeError, OSError, ValueError, AttributeError) as error:
        progress(f"App Server diagnostic stopped: {type(error).__name__}")


def describe_failed_push(failure, server, thread, workspace, expected_hook, progress):
    with suppress(Exception):
        progress("Return indicators: " + (", ".join(failure.indicators) or "none"))
        report_hook_failure(server, thread, workspace, expected_hook, progress)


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


def start_round_trips(claude, codex, work, workspace, env, server, codex_cache, anthropic, openai, rounds, progress):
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
        try:
            with WindowsTerminal([str(codex), "--remote", "unix://", "resume", thread, "--no-alt-screen"],
                                 workspace, env) as codex_terminal:
                codex_terminal.wait(b"1 hook is new or changed")
                codex_terminal.wait(b"id=startup/hooks")
                codex_terminal.send(b"\x1b[B\r")
                codex_terminal.wait(b"state=idle:app=codex")
                exercise_rounds(claude_terminal, codex_terminal, anthropic, openai, binding, isolated_clipboard,
                                sid, thread, rounds, progress=progress)
        except ReturnCommandNotDisplayed as exc:
            describe_failed_push(exc, server, thread, workspace, codex_cache / "hooks" / "codex.json", progress)
            raise
