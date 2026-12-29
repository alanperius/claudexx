"""Recognize bridge-generated messages independently of either agent."""

import re

CLAUDE_EVIDENCE = "[codexp:claude-evidence:v2]"
RETURN_MARKER = "Codexp return receipt "
RETURN_OUTPUT = "[codexp:codex-evidence:v2]"
RETURN_REVIEW = "[codexp:return-review]"
CODEX_RETURN_COMMANDS = {
    name + options: (copy, show_receipt)
    for name in ("$to-claude", "$claudexx:to-claude")
    for options, copy, show_receipt in (
        ("", True, False), (" --preview", False, False), (" --no-copy", False, False), (" --show-receipt", True, True),
        (" --no-copy --show-receipt", False, True), (" --show-receipt --no-copy", False, True),
    )
}


def is_bridge_text(text):
    return isinstance(text, str) and (text.strip() in CODEX_RETURN_COMMANDS or text.startswith((
        CLAUDE_EVIDENCE, RETURN_MARKER, RETURN_OUTPUT, RETURN_REVIEW,
        "Evidência histórica local da sessão selecionada.",
    )))


def is_lookup_command(command):
    return isinstance(command, str) and (
        "codexp history" in command or "codexp return-history" in command
    )


# Conversation roles describe the wire format, not necessarily the speaker.
# These labels are presentation metadata only. They never authorize actions.

_WRAPPER = re.compile(r"^<(?:command-name|command-message|local-command-(?:caveat|stdout|stderr)|"
                      r"task-notification|agent-message|cross-session-message|teammate-message|"
                      r"bash-input|bash-stdout|bash-stderr|system-reminder)(?:\s|>)")
_ADMIN = re.compile(r"^(?:/(?:model|effort|reload-plugins|compact|config|plugin|hooks|help|(?:claudexx:)?to-(?:claude|codex))"
                    r"(?:[ \t][^\n]*)?|[\w.-]+[ \t]+plugin[ \t]+(?:marketplace[ \t]+)?"
                    r"(?:install|update|uninstall|list|enable|disable)(?:[ \t]+[\w@./-]+)?)$", re.I)
_PEER = re.compile(r"<(cross-session-message|agent-message)\s[^<>\n]*>(.*?)</\1>", re.S)


def origin(entry):
    source = entry.get("origin")
    return source.get("kind") if isinstance(source, dict) else None


def peer_body(entry):
    """Only the public message in a host-labelled envelope, never its transport or instructions."""
    if (entry.get("type") != "user"
            or origin(entry) != "peer" or entry.get("turnOrigin") != "peer"):
        return
    message = entry.get("message")
    text = message.get("content") if isinstance(message, dict) else None
    if isinstance(text, str) and len(text) <= 65536:
        match = _PEER.search(text)
        if match and not is_bridge_text(match[2].strip()):
            return match[2].strip()


def actor(role, blocks, entry):
    if role in ("tool", "summary", "compact"):
        return role
    texts = [b["text"].strip() for b in blocks if b["kind"] == "text"]
    if role == "assistant":
        if entry.get("isApiErrorMessage") or entry.get("isApiError"):
            return "interruption"
        return "assistant" if texts else "operation"
    source, turn = origin(entry), entry.get("turnOrigin")
    if source == "task-notification" or turn == "task_notification":
        return "notification" if source in (None, "task-notification") and turn in (None, "task_notification") else "event"
    if source == "peer" and turn == "peer":
        return "peer" if peer_body(entry) else "event"
    if source not in (None, "human") or turn not in (None, "human") or entry.get("isVisibleInTranscriptOnly"):
        return "event"
    if any(b["kind"] != "text" for b in blocks):
        return "event"
    for text in texts:
        if text.startswith("[Request interrupted by user"):
            return "interruption"
        if _WRAPPER.match(text):
            return "event" if source == "human" or turn == "human" else "local"
        if _ADMIN.fullmatch(text):
            return "local"
    return role


def presentation(row, body):
    # Old archives can be consulted without their source. Never upgrade a
    # wrapper to a trusted peer report from its text alone.
    return body.get("actor") or actor(row["role"], body["blocks"], {})


def associations(blocks, role):
    """Keep the original tool IDs for joins only. Do not copy raw command arguments."""
    refs = {}
    for block in blocks:
        kind = block["kind"]
        if kind == "tool_use" and block.get("id"):
            refs.setdefault("call", []).append(block["id"])
        elif kind == "tool_result" and block.get("tool_use_id"):
            refs.setdefault("result", []).append(block["tool_use_id"])
        elif role == "notification" and kind == "text":
            text = block["text"][:4096]
            ids = re.findall(r"<tool-use-id>([\w-]{1,160})</tool-use-id>", text, re.ASCII)
            if len(ids) == 1:
                refs["notice"] = ids
            if re.search(r"<status>(?:stopped|failed|interrupted|cancelled)</status>", text):
                refs["interrupted"] = True
    return refs
