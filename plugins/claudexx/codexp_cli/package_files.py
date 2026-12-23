"""Exact installable files shared by the standalone and history launchers."""

from pathlib import Path
import stat

MODULES = (
    "VERSION", "__init__.py", "__main__.py", "bridge.py", "codex_plugin.py", "codexp.py",
    "continuity.py", "delivery.py", "history.py", "insights.py", "workspace.py", "package_files.py", "picker.py", "platform_paths.py",
    "progress.py", "provenance.py", "retrieval.py", "runtime.py", "selection.py", "storage.py", "transport.py",
    "windows_clipboard.py", "windows_files.py", "windows_peer.py",
)
BACKEND = (Path("LICENSE"), *(Path("codexp_cli") / name for name in MODULES))
LOOKUP = (Path("bin/codexp"), Path("bin/codexp.py"), *BACKEND)
PLUGIN = (*LOOKUP, *map(Path, (
    ".claude-plugin/plugin.json", ".codex-plugin/plugin.json", "codex-skills/to-claude/SKILL.md",
    "hooks/codex-return.py", "hooks/codex.json", "hooks/hooks.json", "hooks/register.js",
    "skills/to-codex/SKILL.md",
)))


def read_member(root, relative):
    file = root / relative
    if file.resolve(strict=True) != file or not stat.S_ISREG(file.lstat().st_mode):
        raise ValueError(f"Distribution file is not a physical regular file: {relative}")
    return file.read_bytes()
