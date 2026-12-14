"""Native hook entry point. Ignore unrelated prompts before loading the transfer code."""

import json
from pathlib import Path
import signal
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from codexp_cli.provenance import CODEX_RETURN_COMMANDS


class HookDeadline(BaseException):
    """Unwind the hook even across handlers for recoverable filesystem errors."""


def deadline_expired(*_):
    raise HookDeadline()


def main():
    try:
        event = json.load(sys.stdin)
    except (OSError, ValueError):
        return
    if not isinstance(event, dict) or event.get("hook_event_name") != "UserPromptSubmit":
        return
    prompt = event.get("prompt")
    if not isinstance(prompt, str) or prompt.strip() not in CODEX_RETURN_COMMANDS:
        return
    signal.signal(signal.SIGALRM, deadline_expired)
    signal.alarm(20)
    try:
        from codexp_cli.codex_plugin import hook_result
        copy, show_receipt = CODEX_RETURN_COMMANDS[prompt.strip()]
        result = hook_result(event, copy=copy, show_receipt=show_receipt)
    except HookDeadline:
        result = {"continue": False,
                  "systemMessage": "Claudexx — Preparation timed out. The last confirmed state is preserved."}
    except Exception:
        result = {"continue": False, "systemMessage": "Claudexx — The local transfer could not finish."}
    finally:
        signal.alarm(0)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
