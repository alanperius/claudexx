"""Recognize bridge-generated messages independently of either agent."""

CLAUDE_EVIDENCE = "[codexp:claude-evidence:v2]"
RETURN_MARKER = "Codexp return receipt "
RETURN_OUTPUT = "[codexp:codex-evidence:v2]"
RETURN_REVIEW = "[codexp:return-review]"
CODEX_RETURN_COMMANDS = {
    "$to-claude": True, "$claudexx:to-claude": True,
    "$to-claude --no-copy": False, "$claudexx:to-claude --no-copy": False,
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
