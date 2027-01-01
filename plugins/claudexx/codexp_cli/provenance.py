"""Recognize bridge-generated messages independently of either agent."""

import json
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

# Version of the filtered projection, independent of row identity or native
# instructions. Version one extracted some peer quotes from unfiltered text.
ATTRIBUTION = 2
_COMMAND = re.compile(r"^<(?:command-name|command-message|local-command-(?:caveat|stdout|stderr)|"
                      r"bash-input|bash-stdout|bash-stderr)(?:\s|>)")
_WRAPPER = re.compile(r"^<(?:task-notification|agent-message|cross-session-message|teammate-message|"
                      r"system-reminder)(?:\s|>)")
_ADMIN = re.compile(r"/(?:model|effort|reload-plugins|compact|config|plugin|hooks|help|(?:claudexx:)?to-(?:claude|codex))"
                    r"(?:[ \t][^\n?]*)?", re.I)
# Package syntax alone cannot prove that the first word is an executable.
_PLUGIN = re.compile(r"(?P<cli>[\w.-]+)[ \t]+plugin[ \t]+(?P<market>marketplace[ \t]+)?"
                     r"(?:install|update|uninstall|list|enable|disable)(?:[ \t]+(?P<target>[\w@./-]+))?", re.I)
_PEER = re.compile(r"<(cross-session-message|agent-message)\s[^<>\n]*>(.*?)</\1>", re.S)


def origin(entry):
    source = entry.get("origin")
    return source.get("kind") if isinstance(source, dict) else None


def peer_body(filtered):
    """Only parse an already filtered envelope. No access to raw event content."""
    if len(filtered) <= 65536:
        match = _PEER.search(filtered)
        if match and not is_bridge_text(match[2].strip()):
            return match[2].strip()


def text_actor(role, text, entry):
    if role in ("summary", "compact"):
        return role
    if role == "assistant":
        if entry.get("isApiErrorMessage") or entry.get("isApiError"):
            return "interruption"
        return role
    source, turn = origin(entry), entry.get("turnOrigin")
    if source == "task-notification" or turn == "task_notification":
        return "notification" if source in (None, "task-notification") and turn in (None, "task_notification") else "event"
    if source == "peer" and turn == "peer":
        return "peer"
    text = text.strip()
    if _COMMAND.match(text):
        return "local"
    if source not in (None, "human") or turn not in (None, "human") or entry.get("isVisibleInTranscriptOnly"):
        return "event"
    if text.startswith("[Request interrupted by user"):
        return "interruption"
    if _WRAPPER.match(text):
        return "event"
    command = _PLUGIN.fullmatch(text)
    if _ADMIN.fullmatch(text):
        return "local"
    if command and command["cli"] in {"claude", "codex"}:
        return "local"
    if command and (command["market"] or "@" in (command["target"] or "")):
        return "ambiguous"
    return role


def verified_command(preview, aliases):
    """Alias choices belong to this transfer. Never persist one as source authorship."""
    if not aliases:
        return False
    try:
        body = json.loads(preview)
    except ValueError:
        return False
    blocks = body["blocks"]
    if len(blocks) != 1 or blocks[0]["kind"] != "text" or body.get("before"):
        return False
    command = _PLUGIN.fullmatch(blocks[0]["text"].strip())
    return bool(command and command["cli"] in aliases)


def block_roles(role, blocks, entry):
    def speaker(block):
        if block["kind"] == "tool_use":
            return "operation"
        if block["kind"] == "tool_result":
            return "tool"
        return text_actor(role, block["text"], entry)
    return [speaker(block) for block in blocks]


def primary(roles):
    # A row still needs a single ranking bucket. Do not lose the individual
    # speakers when a tool result, a command and a human correction coexist.
    for role in ("user", "interruption", "assistant", "peer", "notification", "ambiguous",
                 "operation", "tool", "local", "event"):
        if role in roles:
            return role
    return roles[0]


def speakers(row, body):
    return body.get("speakers") or ([body["actor"]] * len(body["blocks"]) if body.get("actor")
                                     else block_roles(row["role"], body["blocks"], {}))


def presentation(row, body):
    return body.get("actor") or primary(speakers(row, body))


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
