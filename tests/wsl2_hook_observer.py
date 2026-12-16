#!/usr/bin/python3 -I
"""Observe only synthetic fixture questions and forward the installed hook's exact output."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

PYTHON = "/usr/bin/python3"
QUESTION = re.compile(r"Native Claude fixture question ([1-9]|10)\. What changed\?")
MARKER = re.compile(r"Codex-cycle-(?:[1-9]|10)-[a-f0-9]{24}")


def observe():
    args = sys.argv[1:]
    home = Path(os.environ["CLAUDE_CONFIG_DIR"])
    candidate = Path(args[2]) if len(args) == 4 else None
    hook = bool(args and args[-1] == "_plugin-return-hook")
    is_fixture = home == Path(os.environ["CODEXP_HOME"]).parent / "claude-fixture"
    local_cache = bool(candidate is not None and candidate.is_absolute()
                       and candidate.is_relative_to(home / "plugins/cache"))
    arguments_match = bool(candidate is not None and args[:2] == ["-I", "-B"]
                           and candidate.name == "codexp.py")
    if is_fixture and hook:
        event = {"arguments_match": arguments_match, "plugin_cache_match": local_cache}
        with (home.parent / "hook-observations/invocations.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps(event) + "\n")
    if not (hook and arguments_match and local_cache and is_fixture):
        os.execv(PYTHON, [PYTHON, *args])
    raw = sys.stdin.buffer.read(65_537)
    if len(raw) > 65_536:
        raise SystemExit("Synthetic hook input exceeded its diagnostic bound.")
    received = json.loads(raw)
    prompt = received.get("prompt")
    match = QUESTION.fullmatch(prompt) if isinstance(prompt, str) else None
    result = subprocess.run([PYTHON, *args], input=raw, stdout=subprocess.PIPE, timeout=4.5, check=False)
    sys.stdout.buffer.write(result.stdout)
    sys.stdout.buffer.flush()
    if match:
        try:
            output = json.loads(result.stdout)
        except (UnicodeError, ValueError):
            output = {}
        additional = (output.get("hookSpecificOutput") or {}).get("additionalContext") or ""
        evidence = {"hook_rc": result.returncode, "context_bytes": len(additional.encode()),
                    "blocked": output.get("decision") == "block",
                    "markers": [sha256(marker.encode()).hexdigest() for marker in MARKER.findall(additional)]}
        observation = home.parent / "hook-observations" / (match[1] + ".jsonl")
        with observation.open("a", encoding="utf-8") as file:
            file.write(json.dumps(evidence) + "\n")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(observe())
