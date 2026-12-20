#!/usr/bin/python3 -I
"""Relay the pinned hook in disposable WSL and record only synthetic boundary evidence."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic_ns

PYTHON = "/usr/bin/python3"
CLAUDE_LAUNCHER = "b43e7c0c534cf4e52985b4371a3f0a5f4bf4a246927ea8593a33ed70c7d5d0b0"
CODEX_LAUNCHER = "0dbeb7cbad182f8b23ced02a2560652161fca7bc7dd474adc9d13fdf5b9d73e2"
CODEX_COMMANDS = {"$to-claude", "$claudexx:to-claude"}
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
QUESTION = re.compile(r"Native Claude fixture question ([1-9]|10)\. What changed\?")
MARKER = re.compile(r"Codex-cycle-(?:[1-9]|10)-[a-f0-9]{24}")


def append(path, event):
    try:
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event) + "\n")
    except OSError:
        # Missing diagnostics must not change the hook result.
        pass


def launch_indicators(path, options, home, launcher, digest):
    flags = options in (["-I", "-B"], ["-B", "-I"], ["-IB"], ["-BI"])
    named = path.parts[-2:] == launcher.parts[-2:]
    in_profile = in_checkout = verified = False
    if named and path.is_absolute():
        try:
            physical = path.resolve(strict=True)
        except (OSError, RuntimeError):
            physical = None
    else:
        physical = None
    if physical is not None:
        in_profile = physical.is_relative_to(home / "plugins")
        in_checkout = physical == launcher
        if flags and (in_profile or in_checkout):
            try:
                with physical.open("rb") as file:
                    verified = sha256(file.read(4096)).hexdigest() == digest
            except OSError:
                pass
    return {"python_flags_match": flags, "launcher_name_match": named,
            "profile_plugin_path": in_profile, "pinned_checkout_path": in_checkout,
            "launcher_verified": verified}


def observe():
    args = sys.argv[1:]
    root = Path(__file__).resolve().parent
    home = root / "claude-fixture"
    codex = root / "codex-state"
    checkout = os.environ.get("CLAUDEXX_WSL_PRODUCT_ROOT")
    if (not checkout or os.environ.get("CODEX_HOME") != str(codex)
            or os.environ.get("CODEXP_HOME") != str(root / "bridge-state") or not args):
        os.execv(PYTHON, [PYTHON, *args])
    plugin = Path(checkout) / "plugins/claudexx"
    logs = root / "hook-observations"
    codex_scope = None
    if (args[-1] == "_plugin-return-hook" and len(args) >= 2
            and os.environ.get("CLAUDE_CONFIG_DIR") == str(home)):
        indicators = launch_indicators(Path(args[-2]), args[:-2], home,
                                       plugin / "bin/codexp.py", CLAUDE_LAUNCHER)
        append(logs / "invocations.jsonl", indicators)
        deadline = 5
    elif Path(args[-1]).parts[-2:] == ("hooks", "codex-return.py") and (codex_scope := push_scope(logs)):
        report, thread = codex_scope
        indicators = launch_indicators(Path(args[-1]), args[:-1], codex,
                                       plugin / "hooks/codex-return.py", CODEX_LAUNCHER)
        append(report, {"stage": "launcher", **indicators})
        deadline = 32
    else:
        os.execv(PYTHON, [PYTHON, *args])
    if not indicators["launcher_verified"]:
        os.execv(PYTHON, [PYTHON, *args])

    raw = sys.stdin.buffer.read(65_537)
    if len(raw) > 65_536:
        raise SystemExit("Synthetic hook input exceeded its diagnostic bound.")
    if codex_scope is not None:
        append(report, {"stage": "input", **classify_push_input(raw, thread)})
    started = monotonic_ns()
    # A wrapper timeout is an observation failure, not a hook exit result.
    try:
        result = subprocess.run([PYTHON, *args], input=raw, stdout=subprocess.PIPE, timeout=deadline, check=False)
    except subprocess.TimeoutExpired:
        if codex_scope is not None:
            append(report, {"stage": "timeout"})
        print("The synthetic hook observation timed out.", file=sys.stderr)
        return 124
    flushed = False
    try:
        sys.stdout.buffer.write(result.stdout)
        sys.stdout.buffer.flush()
        flushed = True
    finally:
        try:
            elapsed = (monotonic_ns() - started) // 1_000_000
            if codex_scope is None:
                record_return(logs, raw, result, flushed, elapsed)
            else:
                record_push_result(report, result, flushed, elapsed)
        except (OSError, ValueError):
            # Diagnostic parsing or recording must not replace the hook exit.
            pass
    return result.returncode


def push_scope(logs):
    try:
        with (logs / "codex-active.json").open("rb") as file:
            scope = json.loads(file.read(1025))
    except (OSError, ValueError):
        return None
    if not isinstance(scope, dict):
        return None
    thread = scope.get("thread")
    number = scope.get("round")
    if type(number) is int and (number == 0 or number in range(1, 10, 2)) and isinstance(thread, str) and UUID.fullmatch(thread):
        return logs / f"codex-{number}.jsonl", thread
    return None


def classify_push_input(raw, thread):
    try:
        data = json.loads(raw)
    except (UnicodeError, ValueError):
        data = None
    event = data if isinstance(data, dict) else {}
    prompt = event.get("prompt")
    turn = event.get("turn_id")
    return {"submit_event": event.get("hook_event_name") == "UserPromptSubmit",
            "return_command": isinstance(prompt, str) and prompt.strip() in CODEX_COMMANDS,
            "session_matches": event.get("session_id") == thread,
            "turn_present": isinstance(turn, str) and bool(turn.strip())}


def record_push_result(report, result, flushed, elapsed):
    try:
        output = json.loads(result.stdout)
    except (UnicodeError, ValueError):
        output = None
    valid = isinstance(output, dict)
    output = output if valid else {}
    message = output.get("systemMessage")
    message = message if isinstance(message, str) else ""
    categories = {
        "✓ Claudexx — Transfer ready": "ready",
        "Claudexx — Update still pending": "pending",
        "Claudexx — No new Codex evidence": "no_new_evidence",
        "Claudexx — The linked Claude transcript is unavailable": "transcript_unavailable",
        "Claudexx — Preparation timed out": "preparation_timeout",
    }
    status = next((name for prefix, name in categories.items() if message.startswith(prefix)),
                  "other_response" if valid else "no_json_response")
    if status == "ready" and "Status: Already prepared for your next message" in message.splitlines():
        status = "ready_reused"
    append(report, {"stage": "result", "status": status, "hook_rc": result.returncode,
                    "flushed": flushed, "continue_false": output.get("continue") is False,
                    "dispatch_ms": elapsed})


def record_return(logs, raw, result, flushed, elapsed):
    try:
        received = json.loads(raw)
    except (UnicodeError, ValueError):
        return
    prompt = received.get("prompt") if isinstance(received, dict) else None
    match = QUESTION.fullmatch(prompt) if isinstance(prompt, str) else None
    if not match:
        return
    try:
        output = json.loads(result.stdout)
    except (UnicodeError, ValueError):
        output = None
    parsed = isinstance(output, dict)
    output = output if parsed else {}
    fields = output.get("hookSpecificOutput")
    additional = fields.get("additionalContext") if isinstance(fields, dict) else None
    additional = additional if isinstance(additional, str) else ""
    append(logs / (match[1] + ".jsonl"), {
        "hook_rc": result.returncode, "context_bytes": len(additional.encode(errors="surrogatepass")),
        "blocked": output.get("decision") == "block", "flushed": flushed, "valid_output": parsed,
        "dispatch_ms": elapsed,
        "markers": [sha256(marker.encode()).hexdigest() for marker in MARKER.findall(additional)],
    })


if __name__ == "__main__":
    raise SystemExit(observe())
