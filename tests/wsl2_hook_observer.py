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
LAUNCHER = "b43e7c0c534cf4e52985b4371a3f0a5f4bf4a246927ea8593a33ed70c7d5d0b0"
QUESTION = re.compile(r"Native Claude fixture question ([1-9]|10)\. What changed\?")
MARKER = re.compile(r"Codex-cycle-(?:[1-9]|10)-[a-f0-9]{24}")


def append(path, event):
    try:
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event) + "\n")
    except OSError:
        # Missing diagnostics must not change the hook result.
        pass


def launch_indicators(args, home, checkout):
    path = Path(args[-2]) if len(args) >= 2 else Path()
    flags = args[:-2] in (["-I", "-B"], ["-B", "-I"], ["-IB"], ["-BI"])
    named = path.parts[-2:] == ("bin", "codexp.py")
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
        in_checkout = physical == checkout / "plugins/claudexx/bin/codexp.py"
        if flags and (in_profile or in_checkout):
            try:
                with physical.open("rb") as file:
                    verified = sha256(file.read(4096)).hexdigest() == LAUNCHER
            except OSError:
                pass
    return {"python_flags_match": flags, "launcher_name_match": named,
            "profile_plugin_path": in_profile, "pinned_checkout_path": in_checkout,
            "launcher_verified": verified}


def observe():
    args = sys.argv[1:]
    root = Path(__file__).resolve().parent
    home = root / "claude-fixture"
    checkout = os.environ.get("CLAUDEXX_WSL_PRODUCT_ROOT")
    if (not checkout or os.environ.get("CLAUDE_CONFIG_DIR") != str(home)
            or os.environ.get("CODEXP_HOME") != str(root / "bridge-state")
            or not args or args[-1] != "_plugin-return-hook"):
        os.execv(PYTHON, [PYTHON, *args])
    indicators = launch_indicators(args, home, Path(checkout))
    logs = root / "hook-observations"
    append(logs / "invocations.jsonl", indicators)
    if not indicators["launcher_verified"]:
        os.execv(PYTHON, [PYTHON, *args])

    raw = sys.stdin.buffer.read(65_537)
    if len(raw) > 65_536:
        raise SystemExit("Synthetic hook input exceeded its diagnostic bound.")
    started = monotonic_ns()
    # The diagnostic subprocess is capped at five seconds. A timeout is a
    # diagnostic failure, rather than a preserved hook exit or delivery result.
    try:
        result = subprocess.run([PYTHON, *args], input=raw, stdout=subprocess.PIPE, timeout=5, check=False)
    except subprocess.TimeoutExpired:
        print("The synthetic hook observation timed out.", file=sys.stderr)
        return 124
    flushed = False
    try:
        sys.stdout.buffer.write(result.stdout)
        sys.stdout.buffer.flush()
        flushed = True
    finally:
        try:
            record_return(logs, raw, result, flushed, (monotonic_ns() - started) // 1_000_000)
        except (OSError, ValueError):
            # Diagnostic parsing or recording must not replace the hook exit.
            pass
    return result.returncode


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
