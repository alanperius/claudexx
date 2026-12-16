"""Native hook entry point. Ignore unrelated prompts before loading the transfer code."""

import json
from pathlib import Path
import signal
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from codexp_cli.provenance import CODEX_RETURN_COMMANDS


class HookDeadline(BaseException):
    """Unwind the hook even across handlers for recoverable filesystem errors."""


def deadline_expired(*_):
    raise HookDeadline()


def prepare(event, prompt):
    from codexp_cli.codex_plugin import hook_result

    copy, show_receipt = CODEX_RETURN_COMMANDS[prompt.strip()]
    return hook_result(event, copy=copy, show_receipt=show_receipt)


def windows_prepare(event):
    process = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--prepare-local"],
                             input=json.dumps(event), encoding="ascii", capture_output=True, check=True, timeout=20)
    answer = json.loads(process.stdout)
    if not isinstance(answer, dict) or answer.get("continue") is not False:
        raise ValueError("Invalid local hook result")
    return answer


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
    native_alarm = sys.platform != "win32"
    if native_alarm:
        signal.signal(signal.SIGALRM, deadline_expired)
        signal.alarm(20)
    try:
        if native_alarm or sys.argv[1:] == ["--prepare-local"]:
            result = prepare(event, prompt)
        else:
            result = windows_prepare(event)
    except (HookDeadline, subprocess.TimeoutExpired):
        result = {"continue": False,
                  "systemMessage": "Claudexx — Preparation timed out. The last confirmed state is preserved."}
    except Exception:
        result = {"continue": False, "systemMessage": "Claudexx — The local transfer could not finish."}
    finally:
        if native_alarm:
            signal.alarm(0)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
