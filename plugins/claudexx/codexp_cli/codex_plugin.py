"""Resolve a trusted Codex hook's current thread to the existing Claude bridge."""

import json
import time

from . import codexp, history as h, platform_paths


def bound_origin(thread, home):
    base = platform_paths.private_state()
    profiles = base / "profiles"
    if not profiles.exists() and not profiles.is_symlink():
        raise h.TransferError("No linked Claude sessions are available in the private archive.")
    profiles = h.private(profiles, directory=True)
    matches = []
    for folder in profiles.iterdir():
        if folder.is_symlink() or not folder.is_dir():
            continue
        sessions = h.private(folder, directory=True) / "sessions"
        if not sessions.exists() and not sessions.is_symlink():
            continue
        for directory in h.private(sessions, directory=True).iterdir():
            if directory.is_symlink() or not directory.is_dir():
                continue
            path = h.private(directory, directory=True) / "binding.json"
            if not path.exists() and not path.is_symlink():
                continue
            try:
                state = json.loads(h.private(path).read_text(encoding="utf-8"))
            except (OSError, ValueError, h.TransferError):
                continue
            if not isinstance(state, dict):
                continue
            if (state.get("thread_id") != thread or state.get("uuid") != directory.name
                    or state.get("profile_id", folder.name) != folder.name):
                continue
            if state.get("codex_home") and state["codex_home"] != str(home):
                continue
            matches.append((folder, state.get("origin_profile"), directory.name))
    if len(matches) != 1:
        raise h.TransferError("No unique Claude link for this Codex session and home.")
    folder, origin, source = matches[0]
    if not origin:
        raise h.TransferError("Run /to-codex once from the original Claude tab with the current Claudexx plugin.")
    profile = h.require_profile(origin)
    if platform_paths.profile_state(base, profile) != folder:
        raise h.TransferError("The saved origin does not match the authorized Claude profile.")
    return profile, h.session_id(source)


def outcome(event, *, copy):
    deadline = time.monotonic() + 16
    thread = h.session_id(event.get("session_id"))
    turn = h.identifier(event.get("turn_id"))
    if not turn:
        raise h.TransferError("The Codex hook did not identify its active turn.")
    home = codexp.codex_home()
    profile, source = bound_origin(thread, home)
    codexp.configure(profile=profile)
    packet = codexp.prepare_return(thread, None, hook_turn=turn, expected_home=home, deadline=deadline,
                                   source_id=source)
    if packet.get("empty"):
        return "Claudexx — No new finalized Codex evidence."
    if not packet["available"]:
        return "Claudexx — The Claude transcript is unavailable. The prepared receipt remains in the private archive."
    command = packet.get("command")
    copied = bool(command and copy and codexp.copy_launch_command(command))
    clipboard = "Copied" if copied else "Manual copy needed" if command and copy else "Skipped"
    lines = ["✓ Claudexx — Transfer ready", "", "Context: Incremental",
             f"Claude: {packet['claude_alias'] or 'No resume alias'} ({packet['claude_alias_source']})",
             f"Codex: {packet['codex_alias']} ({packet['codex_alias_source']})", f"Clipboard: {clipboard}"]
    if command:
        lines += ["", command, "", "Paste the command in another terminal tab and press Enter."]
    lines += ["", "If the original Claude tab is open, submit this receipt there:", "", packet["receipt"]]
    return "\n".join(lines)


def hook_result(event, *, copy):
    try:
        message = outcome(event, copy=copy)
    except h.TransferError as exc:
        message = f"Claudexx — {exc}"
    except TimeoutError:
        message = "Claudexx — Preparation timed out. The last confirmed state is preserved."
    except Exception:
        # A recognized local command must not fall through to inference on an unexpected failure.
        message = "Claudexx — The current session or its private return state could not be verified."
    return {"continue": False, "systemMessage": message}
