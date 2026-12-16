"""Round-trip the official Windows CLIs in a private desktop with local providers."""

from contextlib import ExitStack, suppress
import ctypes
import json
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

from codexp_cli import history, package_files
from codexp_cli import windows_clipboard as clipboard
from native_console_fixture import (ClaudeScreenTimeout, assert_request_budget, codex_turn, exercise_rounds,
                                    fixture_transcript, new_return, text_blocks)
from windows_backend_trace import parse_sites
from windows_native_console import ReturnCommandNotDisplayed, WindowsClaude, WindowsTerminal

HOOK_STDERR = "claudexx-fixture-hook.stderr"
STDERR_REDIRECT = " 2>" + HOOK_STDERR
HOOK_ERRORS = {
    "access is denied": "access-denied",
    "permission denied": "permission-denied",
    "failed to spawn": "spawn-failed",
    "hook returned invalid user prompt submit json output": "invalid-hook-json",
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
    "unexpected token": "shell-unexpected-token",
    "missing the terminator": "shell-missing-terminator",
    "was unexpected at this time": "shell-unexpected-argument",
    "the syntax of the command is incorrect": "cmd-invalid-syntax",
    "can't open file": "cannot-open-python-file",
    "python was not found": "python-not-found",
}
CLAUDE_FIXTURE_STAGES = frozenset({
    "ready composer", "visible draft", "workspace dialog", "selected fixture workspace",
    "fixture workspace", "selected placeholder key", "Claude editor", "first transfer",
    "Pull", "marker recovery", "ordinary follow-up", "independent Claude decision", "incremental transfer",
    "linked Claude resumed by UUID", "resumed Claude response", "resumed return retry armed",
})
CLAUDE_SCREEN_HINTS = {
    "Quick safety check": "workspace-dialog",
    "Do you want to use this API key?": "key-dialog",
    "/effort": "effort-hint",
    "for shortcuts": "shortcuts-hint",
    "for agents": "agents-hint",
    "auto mode on": "auto-mode-hint",
    "esc to interrupt": "working",
    "API Error": "provider-error",
    "Update still pending": "delivery-note",
    "Transfer: Incremental": "incremental-transfer-visible",
    "Transfer: Existing link": "existing-link-visible",
    "No new excerpts sent": "no-new-excerpts",
    "Previous transfer unconfirmed": "unconfirmed-forward-transfer",
    "could not run the local transfer launcher": "launcher-error",
    "could not prepare the transfer": "prepare-error",
    "Open the command in an isolated Claude Code profile": "profile-or-local-error",
    "reports an active writer": "active-writer",
    "The active conversation branch changed": "archive-branch-changed",
    "The transcript": "transcript-message",
    "App Server recusou": "app-server-refusal",
}
CLAUDE_BACKEND_ERRORS = {
    "reports an active writer": "active-writer",
    "is still in use": "transfer-in-use",
    "app server recusou": "app-server-refusal",
    "did not confirm the selected codex home": "app-server-identity",
    "could not verify the linked codex session": "unverified-thread",
    "the active conversation branch changed": "archive-branch-changed",
    "the transcript changed": "transcript-changed",
    "the transcript was replaced": "transcript-replaced",
    "the transcript does not match": "transcript-profile-mismatch",
    "no eligible messages": "no-eligible-messages",
    "open the command in an isolated claude code profile": "generic-prepare-error",
}
SHORT_RESUME_HINTS = {
    "sign in with chatgpt": "sign-in",
    "sign in with device code": "sign-in-device",
    "provide your own api key": "api-key-choice",
    "use session directory": "directory-selection",
    "1 hook is new or changed": "hook-trust",
    "this conversation is open in another app": "active-writer",
    "already has an active writer": "active-writer-error",
    "no conversation found": "missing-thread",
    "cannot resume": "resume-error",
    "failed to connect": "connection-error",
    "fixture native runner verified the test response": "fixture-history",
    "openai codex": "codex-header",
    "permission denied": "permission",
    "os error 5": "access-denied",
}


def diagnostic_marketplace(repository, work):
    """Create an instrumented copy of the exact fixture package and catalogs."""
    catalog = work / "hook diagnostic marketplace"
    package = Path("plugins/claudexx")
    for relative in (Path(".agents/plugins/marketplace.json"), Path(".claude-plugin/marketplace.json"),
                     *(package / file for file in package_files.PLUGIN)):
        target = catalog / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(package_files.read_member(repository, relative))
    hook = catalog / package / "hooks/codex.json"
    settings = json.loads(hook.read_bytes())
    settings["hooks"]["UserPromptSubmit"][0]["hooks"][0]["commandWindows"] += STDERR_REDIRECT
    hook.write_text(json.dumps(settings), encoding="utf-8")
    return catalog


def report_stderr(workspace, progress):
    output = workspace / HOOK_STDERR
    try:
        info = output.lstat()
    except FileNotFoundError:
        progress("Hook stderr file was not created.")
        return
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or output.resolve(strict=True) != output):
        raise ValueError("Unexpected diagnostic file identity")
    with output.open("rb") as stream:
        bounded = stream.read(4096)
    encoding = "utf-16" if bounded.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8"
    details = bounded.decode(encoding, errors="replace").lower()
    causes = [label for text, label in HOOK_ERRORS.items() if text in details]
    progress(f"Hook stderr sampled bytes: {len(bounded)}, classified result: {', '.join(causes) or 'none'}")


def fixture_hook_command(hook):
    settings = json.loads(hook.read_bytes())
    return settings["hooks"]["UserPromptSubmit"][0]["hooks"][0]["commandWindows"]


def run_launcher_probe(invocation, workspace, env, event):
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        result = subprocess.run(invocation, cwd=workspace, env=env, input=event, stdout=output,
                                stderr=errors, timeout=10)
        output.seek(0)
        errors.seek(0)
        return result.returncode, output.read(2049), errors.read(2049)


def launcher_verdict(output):
    if not output.strip():
        return "empty"
    if len(output) > 2048:
        return "oversized"
    try:
        value = json.loads(output)
    except ValueError:
        return "invalid-json"
    if isinstance(value, dict) and value.get("continue") is False and "UUID" in str(value.get("systemMessage", "")):
        return "expected-rejection"
    return "unexpected-json"


def describe_claude_timeout(claude, exc, anthropic, progress):
    screen = claude.return_view()
    stage = exc.stage if exc.stage in CLAUDE_FIXTURE_STAGES else "unclassified"
    hints = [name for message, name in CLAUDE_SCREEN_HINTS.items() if message in screen]
    composer = bool(re.search(r"^\s*❯\s*$", screen, re.M))
    progress(f"Claude fixture timeout at {stage}: empty composer={composer}, "
             f"hints={','.join(hints) or 'none'}, loopback_requests={len(anthropic.captured)}")
    if stage == "visible draft" and getattr(claude, "checking_incremental_draft", False):
        rows = claude.composer_lines(screen)
        last = rows[-1] if rows else ""
        expected = claude.incremental_command
        shared = 0
        for observed, required in zip(last, expected):
            if observed != required:
                break
            shared += 1
        blocked = any(indicator in screen.lower() for indicator in claude.input_blockers)
        progress(f"Incremental draft diagnostic: composer_length={len(last)}, matching_prefix={shared}, "
                 f"command_visible={expected in screen}, blocked={blocked}")


def probe_incremental_backend(launcher, env, workspace, source, sid, providers, progress):
    """Compare the exact installed backend after a failed TUI transfer in the test fixture."""
    counts = tuple(map(len, providers))
    event = json.dumps({"session_id": sid, "transcript_path": str(source), "command_args": "--no-copy"}).encode()
    observer = Path(__file__).with_name("windows_backend_trace.py")
    status, stdout, stderr = run_launcher_probe([sys.executable, "-I", "-B", str(observer), str(launcher)],
                                               workspace, env, event)
    if stdout.strip() and len(stdout) <= 2048:
        try:
            result = json.loads(stdout.splitlines()[-1])
        except ValueError:
            result = {}
    else:
        result = {}
    transfer = result.get("transfer") if isinstance(result, dict) else None
    category = transfer if status == 0 and transfer in ("initial", "incremental", "reuse", "no-excerpts") else "unverified"
    error = result.get("error") if isinstance(result, dict) else None
    error = error.lower() if isinstance(error, str) else ""
    labels = [label for text, label in CLAUDE_BACKEND_ERRORS.items() if text in error]
    category_error = ",".join(labels) or ("unclassified" if status else "none")
    progress(f"Direct Claude backend after TUI timeout: exit={status}, transfer={category}, "
             f"error={category_error}, "
             f"new_loopback_requests={tuple(map(len, providers)) != counts}")
    if status:
        progress("Observed backend exception sites: " + (", ".join(parse_sites(stderr)) or "none"))


def describe_rollout_boundary(server, thread_id, home, progress):
    """Report only the path form and the result of the existing containment comparison."""
    thread = server.request("thread/read", {"threadId": thread_id}, timeout=5)["thread"]
    if thread.get("id") != thread_id:
        raise AssertionError("Unexpected thread in rollout diagnostic")
    rollout = thread.get("path")
    extended = isinstance(rollout, str) and rollout.startswith("\\\\?\\")
    under_home = normalized_under = False
    if isinstance(rollout, str) and rollout:
        home = Path(home).resolve()
        under_home = Path(rollout).resolve().is_relative_to(home)
        if extended:
            normalized_under = Path(rollout[4:]).resolve().is_relative_to(home)
    progress(f"Rollout boundary diagnostic: ephemeral={thread.get('ephemeral') is True}, "
             f"has_path={bool(rollout)}, extended={extended}, current_comparison={under_home}, "
             f"comparison_without_prefix={normalized_under}")


def check_fixture_hook_launcher(hook, workspace, env, progress):
    """Reproduce the installed launcher through CMD and Codex's PowerShell fallback."""
    command = fixture_hook_command(hook).removesuffix(STDERR_REDIRECT)
    system = Path(env["SYSTEMROOT"])
    powershell = Path(system.anchor) / "Program Files" / "PowerShell" / "7" / "pwsh.exe"
    if not powershell.is_file():
        powershell = system / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    wrapper = "\nif ($?) { exit 0 }\nif ($LASTEXITCODE) { exit $LASTEXITCODE }\nexit 1"
    shell_args = [powershell, "-NoProfile", "-NonInteractive", "-Command"]
    invocations = {
        "cmd": f'"{env["COMSPEC"]}" /D /S /C "{command}"',
        "PowerShell": [*shell_args, command + wrapper],
    }
    hook_env = {**env, "PLUGIN_ROOT": str(hook.parent.parent)}
    probe = b'{"hook_event_name":"UserPromptSubmit","prompt":"$claudexx:to-claude"}'
    clean_env = {key: value for key, value in hook_env.items() if key.upper() != "PATHEXT"}
    for label, probe_env in (("standard PATHEXT", hook_env), ("no PATHEXT", clean_env)):
        for shell, invocation in invocations.items():
            code, output, errors = run_launcher_probe(invocation, workspace, probe_env, probe)
            details = errors.decode("utf-8", errors="replace").lower()
            causes = [name for message, name in HOOK_ERRORS.items() if message in details]
            progress(f"Installed hook launcher {shell} ({label}) exit: {code}, JSON: {launcher_verdict(output)}, "
                     f"stderr: {', '.join(causes) or ('unclassified' if errors else 'empty')}")

    check_pipe = 'python.exe -I -B -c "import sys; print(sys.stdin.buffer.read().hex())"'
    shell_marker = b"fixture-shell-output"
    shell_check = "[Console]::WriteLine('fixture-shell-output')\n" + check_pipe
    expected_input = {(probe + ending).hex().encode(): verdict for ending, verdict in
                      ((b"", "exact"), (b"\n", "appended-newline"), (b"\r\n", "appended-newline"))}
    expected_input[b""] = "empty-input"
    for label, script in (("native standard input", shell_check),
                          ("explicit pipeline", "$input | " + check_pipe)):
        code, output, errors = run_launcher_probe([*shell_args, script + wrapper], workspace, hook_env, probe)
        lines = output.splitlines()
        if label == "native standard input":
            progress(f"PowerShell console output observed: {bool(lines and lines[0] == shell_marker)}")
            lines = lines[1:] if lines and lines[0] == shell_marker else lines
        verdict = expected_input.get(lines[0], "changed") if len(lines) == 1 else "unexpected-output"
        progress(f"PowerShell {label} exit: {code}, input: {verdict}, stderr: {bool(errors)}")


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
        windows_command = installed[0].get("command") == fixture_hook_command(expected_hook)
        progress(f"App Server selected the Windows hook command: {windows_command}")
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
            exit_code = re.search(r"(?m)^hook exited with code (-?[0-9]{1,10})\s*$", details)
            if exit_code:
                causes.append(f"exit-code-{exit_code[1]}")
            progress(f"App Server submit hook status: {state}, classified result: {', '.join(causes) or 'none'}")
            return
        progress("App Server diagnostic did not observe a matching submit hook result.")
    except (history.TransferError, AssertionError, LookupError, TypeError, OSError, ValueError, AttributeError) as error:
        progress(f"App Server diagnostic stopped: {type(error).__name__}")


def describe_failed_push(failure, server, thread, workspace, expected_hook, progress, *, diagnose_hook=False):
    with suppress(Exception):
        progress("Return indicators: " + (", ".join(failure.indicators) or "none"))
        if diagnose_hook:
            report_stderr(workspace, progress)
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


def verify_resumed_return(launch_claude, codex_tui, anthropic, openai, binding, launcher, workspace, env,
                          sid, thread, number, progress):
    marker = f"Codex-cycle-{number}-{uuid4().hex[:24]}"
    codex_turn(codex_tui, openai, f"Synthetic update: {marker}", marker)
    state = json.loads(binding.read_bytes())
    previous = state["return_pending"]["receipt"]
    counts = len(openai.received), len(anthropic.captured)
    offset = len(codex_tui.output)
    codex_tui.prompt("$to-claude")
    codex_tui.wait(b"$claudexx:to-claude", after=offset)
    codex_tui.send(b"\r")
    receipt = new_return(codex_tui, binding, previous, (openai, anthropic), counts)
    assert isolated_clipboard() == f"claude --resume {sid}".encode()

    def request(terminal, question, reply, expected):
        start = len(anthropic.captured)
        terminal.submit(question)
        deadline = time.monotonic() + 16
        matching = []
        while time.monotonic() < deadline and not matching:
            terminal.drain()
            matching = [item for item in anthropic.captured[start:] if question in json.dumps(item)]
        assert len(matching) == 1, "The resumed Claude request did not reach the fixture provider."
        terminal.wait_screen(lambda view: reply in view and terminal.ready(view), "resumed Claude response")
        assert sum(part.count(marker) for part in text_blocks(matching[0])) == expected

    with launch_claude(sid) as terminal:
        terminal.wait_screen(terminal.ready, "linked Claude resumed by UUID")
        request(terminal, f"Native Claude fixture question {number}. What changed after resume?", marker, 1)
        attempted = json.loads(binding.read_bytes())["return_attempt"]
        assert attempted["receipt"] == receipt
        request(terminal, f"Independent follow up {number}.", "Mock reply.", 0)
        assert json.loads(binding.read_bytes())["return_attempt"] == attempted

        before_retry = len(anthropic.captured)
        terminal.submit("/to-claude --retry")
        terminal.wait_screen(lambda view: "Updates ready for your next message" in view, "resumed return retry armed")
        retried = json.loads(binding.read_bytes())
        assert retried["return_pending"]["receipt"] == retried["return_retry"] == receipt
        assert len(anthropic.captured) == before_retry
        request(terminal, f"Native Claude fixture question {number}. What changed after retry?", marker, 1)
        state = json.loads(binding.read_bytes())
        assert state["return_attempt"] != attempted and state["return_attempt"]["receipt"] == receipt
        assert "return_checkpoint" not in state

        command = [sys.executable, "-I", "-B", str(launcher), "return-history", sid, receipt, "--ack"]
        status, _, _ = run_launcher_probe(command, workspace, env, b"")
        assert status == 0
        state = json.loads(binding.read_bytes())
        assert state["thread_id"] == thread and state["uuid"] == sid
        assert state["return_checkpoint"]["last_receipt"] == receipt and not state.get("return_pending")

    assert (len(openai.received), len(anthropic.captured)) == (counts[0], counts[1] + 3)
    progress("Closed Claude resumed by UUID; explicit retry and acknowledgement passed with no local preparation requests.")


def describe_short_resume(terminal, progress):
    with suppress(Exception):
        display = terminal.return_view().lower()
        raw = bytes(terminal.output).lower()
        hints = sorted({label for text, label in SHORT_RESUME_HINTS.items()
                        if text in display or text.encode() in raw})
        progress(f"Short resume startup: closed={terminal.terminal.closed}, "
                 f"visible_text={any(char.isalnum() for char in display)}, hints={','.join(hints) or 'none'}.")


def prepare_short_resume(root, workspace, env, openai, claude_cache):
    before = len(openai.received)
    profile = root / "claude"
    profile.mkdir()
    env = {**env, "CLAUDE_CONFIG_DIR": str(profile), "CODEXP_HOME": str(root / "bridge")}
    sid, source = fixture_transcript(profile, workspace, "2.1.347")
    launcher = claude_cache / "bin" / "codexp.py"
    payload = json.dumps({"session_id": sid, "transcript_path": str(source), "command_args": ""}).encode()
    status, stdout, _ = run_launcher_probe([sys.executable, "-I", "-B", str(launcher), "_mod-command"],
                                           workspace, env, payload)
    if status or not stdout.strip() or len(stdout) > 2048:
        raise AssertionError("Could not prepare the new short-resume fixture.")
    details = json.loads(stdout.splitlines()[-1])
    thread = history.session_id(details["thread_id"])
    command = isolated_clipboard()
    if details["alias"] != "codex" or command != f"codex resume {thread}".encode():
        raise AssertionError("The fresh fixture did not produce the bound short resume command.")
    assert len(openai.received) == before
    binding, = (root / "bridge").rglob("binding.json")
    return thread, command, binding


def verify_short_resume(codex, workspace, env, server, openai, prepared, progress):
    thread, command, binding = prepared
    before = len(openai.received)
    original = binding.read_bytes()

    def loaded():
        return thread in server.request("thread/loaded/list", {}, timeout=3)["data"]

    deadline = time.monotonic() + 16
    while loaded():
        if time.monotonic() >= deadline:
            raise AssertionError("The prepared fixture thread did not unload from the foreground process.")
        time.sleep(0.2)

    def opens_on_foreground(options):
        if loaded():
            raise AssertionError("The fixture thread was already loaded before opening its resume command.")
        args = [str(codex), *options, *command.decode("ascii").split()[1:]]
        with WindowsTerminal(args, workspace, env) as terminal:
            deadline = time.monotonic() + 16
            while time.monotonic() < deadline:
                terminal.drain()
                if loaded():
                    return True
                if terminal.terminal.closed:
                    break
                time.sleep(0.1)
            describe_short_resume(terminal, progress)
        return False

    progress("Opening the saved short resume command without an observer subscription or a model prompt")
    default_attachment = opens_on_foreground(())
    if not default_attachment:
        root = Path(env["CLAUDEXX_HOSTED_FIXTURE_ROOT"]).resolve(strict=True)
        home = Path(env["CODEX_HOME"]).resolve(strict=True)
        if home != root / "codex":
            raise AssertionError("The Windows feature probe requires the assigned disposable Codex home.")
        config = home / "config.toml"
        previous_config = config.read_bytes()
        if b"[features]" in previous_config:
            raise AssertionError("Expected the fixture config without an existing features table.")
        progress("Repeating the short command with only daemon auto-start disabled in the disposable config")
        try:
            config.write_bytes(previous_config + b"\n[features]\ndaemon_auto_start = false\n")
            scoped_attachment = opens_on_foreground(())
        finally:
            config.write_bytes(previous_config)
        if not scoped_attachment:
            if opens_on_foreground(("--remote", "unix://")):
                progress("Explicit Unix attachment loaded the same thread on the existing foreground process.")
            raise AssertionError("Implicit resume did not load the linked thread on the foreground process.")
    if len(openai.received) != before or binding.read_bytes() != original:
        raise AssertionError("Opening the linked thread changed its binding or invoked the local provider.")
    mode = "default" if default_attachment else "fixture-auto-start-disabled"
    progress(f"The short resume loaded the exact linked thread without a prompt: mode={mode}.")
    return mode


def start_round_trips(claude, codex, work, workspace, env, server, claude_cache, codex_cache, anthropic, openai,
                      rounds, progress, *, diagnose_hook=False):
    hook = codex_cache / "hooks" / "codex.json"
    progress("Checking the installed Windows hook launcher with synthetic input")
    check_fixture_hook_launcher(hook, workspace, env, progress)
    profile = Path(env["CLAUDE_CONFIG_DIR"])
    (profile / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True, "theme": "dark"}), encoding="utf-8")
    sid, source = fixture_transcript(profile, workspace, "2.1.347")

    def launch_claude(session):
        return WindowsClaude([str(claude), "--resume", str(session), "--model", "haiku", "--effort", "low", "--tools", ""],
                             workspace, env)

    progress("Opening the official Claude TUI in the disposable profile")
    with ExitStack() as initial_claude:
        claude_terminal = initial_claude.enter_context(launch_claude(source))
        try:
            claude_terminal.approve_fixture_workspace()
            claude_terminal.submit("/to-codex --claude-alias claude")
            claude_terminal.wait_screen(lambda view: "Direction: Claude" in view and "codex resume" in view,
                                        "first transfer")
        except ClaudeScreenTimeout as exc:
            with suppress(Exception):
                describe_claude_timeout(claude_terminal, exc, anthropic, progress)
            raise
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
                assert_request_budget(anthropic, openai, rounds)
                initial_claude.close()
                verify_resumed_return(launch_claude, codex_terminal, anthropic, openai, binding,
                                      claude_cache / "bin" / "codexp.py", workspace, env, sid, thread,
                                      rounds + 1, progress)
        except ReturnCommandNotDisplayed as exc:
            describe_failed_push(exc, server, thread, workspace, hook, progress, diagnose_hook=diagnose_hook)
            raise
        except ClaudeScreenTimeout as exc:
            with suppress(Exception):
                describe_claude_timeout(claude_terminal, exc, anthropic, progress)
            if exc.stage == "incremental transfer":
                with suppress(Exception):
                    describe_rollout_boundary(server, thread, env["CODEX_HOME"], progress)
                with suppress(Exception):
                    probe_incremental_backend(claude_cache / "bin" / "codexp.py", env, workspace, source, sid,
                                              (openai.received, anthropic.captured), progress)
            raise
