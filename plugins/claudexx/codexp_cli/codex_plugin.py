"""Resolve a trusted Codex hook's current thread to the existing Claude bridge."""

import json
import time

from . import codexp, history as h, platform_paths


def bound_origin(thread, home):
    base = platform_paths.private_state()
    profiles = base / "profiles"
    if not profiles.exists() and not profiles.is_symlink():
        raise h.TransferError("No Claude link is available. Run /to-codex in the original Claude conversation first.")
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
        raise h.TransferError("No unique Claude link for this Codex session. Run /to-codex from the original Claude tab.")
    folder, origin, source = matches[0]
    if not origin:
        raise h.TransferError("Run /to-codex once from the original Claude tab with the current Claudexx plugin.")
    profile = h.require_profile(origin)
    if platform_paths.profile_state(base, profile) != folder:
        raise h.TransferError("The saved origin does not match the authorized Claude profile.")
    return profile, h.session_id(source)


def outcome(event, *, copy, show_receipt=False):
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
        return "Claudexx — No new Codex evidence to send. Only finalized turns are eligible."
    if not packet["available"]:
        return ("Claudexx — The linked Claude transcript is unavailable. The update remains in the private archive."
                + ("\n\nRecovery receipt:\n" + packet["receipt"] if show_receipt else ""))
    command = packet.get("command")
    copied = bool(command and copy and codexp.copy_launch_command(command))
    clipboard = "Copied" if copied else "Manual copy needed" if command and copy else "Skipped"
    status = "Already prepared; awaiting Claude" if packet["reused"] else "Prepared; awaiting Claude"
    lines = ["✓ Claudexx — Transfer ready", "", "Direction: Codex → Claude", "Transfer: Incremental",
             f"Pending evidence records: {packet['record_count']}", f"Status: {status}",
             f"Claude: {packet['claude_alias'] or 'No resume alias'} ({packet['claude_alias_source']})",
             f"Codex: {packet['codex_alias']} ({packet['codex_alias_source']})", f"Clipboard: {clipboard}", "",
             "Already open? Switch to the linked Claude tab, run /to-claude, then send your next message."]
    if command:
        lines += ["", "Session closed? Run this command in a terminal:", "", command, "",
                  "Send your next message in the resumed Claude session to receive the update."]
    else:
        lines += ["", "Session closed? Open the linked conversation with Claude Code's session picker.",
                  "Set a resume alias with /to-codex --claude-alias in that conversation for future transfers."]
    if show_receipt:
        lines += ["", "Recovery receipt:", packet["receipt"]]
    return "\n".join(lines)


def hook_result(event, *, copy, show_receipt=False):
    try:
        message = outcome(event, copy=copy, show_receipt=show_receipt)
    except h.TransferError as exc:
        message = f"Claudexx — {exc}"
    except TimeoutError:
        message = "Claudexx — Preparation timed out. The last confirmed state is preserved."
    except Exception:
        # A recognized local command must not fall through to inference on an unexpected failure.
        message = "Claudexx — The current session or its private return state could not be verified."
    return {"continue": False, "systemMessage": message}
