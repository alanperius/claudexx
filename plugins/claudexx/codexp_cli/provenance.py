"""Recognize bridge-generated messages independently of either agent."""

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
