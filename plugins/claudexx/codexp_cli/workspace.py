"""Read-only, bounded workspace observations. No attribution from Git or timestamps."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat

from . import history as h


CAP = 128
UNMERGED = {b"DD", b"AU", b"UD", b"UA", b"DU", b"AA", b"UU"}
OMIT = {".git", ".codex", ".claude", ".ssh", "node_modules", "vendor", ".venv", "__pycache__"}
SAFE = re.compile(r"[A-Za-z0-9._+ @()/\-]{1,240}")


def physical(root):
    root = Path(root)
    try:
        info = root.lstat()
        if (not stat.S_ISDIR(info.st_mode) or root.resolve(strict=True) != root
                or getattr(info, "st_file_attributes", 0) & 1024):
            raise OSError
    except (OSError, RuntimeError) as exc:
        raise h.TransferError("The linked workspace is missing or redirected. Restore it before transferring.") from exc
    return [info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", None)]


def guard(state, root):
    key = state.get("workspace_v1")
    if key is None and state.get("cwd") is not None:
        # Legacy links have a physical path but no historical inode. Never
        # adopt a different workspace when refreshing one of those links.
        saved = state["cwd"]
        if not isinstance(saved, str) or not root or str(root) != saved:
            raise h.TransferError("The linked session belongs to another workspace.")
        physical(root)
    if key is not None:
        if not isinstance(key, dict) or not root or str(root) != key.get("path") or physical(root) != key.get("id"):
            raise h.TransferError("The physical workspace changed. Check the original worktree before transferring.")


def relative(root, value):
    if not isinstance(value, str) or not value:
        return None
    local = Path(value)
    if (local.anchor and not local.is_absolute()) or (os.name == "nt" and local.drive.startswith("\\\\")):
        return None
    if local.is_absolute():
        try:
            local = local.relative_to(root)
        except ValueError:
            return None
    text = local.as_posix()
    if (not SAFE.fullmatch(text) or text in ("", ".") or h.SENSITIVE_PATH.search(text)
            or h.SECRET.search(text) or h.SENSITIVE_FIELD_NAME.search(text)
            or any(p in OMIT or p == ".." for p in (q.casefold() for q in PurePosixPath(text).parts))
            or len(local.parts) > 24):
        return None
    return text


def stamp(root, name):
    """Metadata only, including for large files. No directory walk or blob reads."""
    if relative(root, name) != name or Path(name).anchor:
        return None
    path = root
    for part in PurePosixPath(name).parts:
        path = path / part
        try:
            info = path.lstat()
        except FileNotFoundError:
            return "absent"
        except OSError:
            return None
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
            return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return None
    data = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    return hashlib.sha256(repr(data).encode()).hexdigest()


def porcelain(raw):
    """Yield destination and original name for NUL-delimited v1 renames."""
    fields = iter(raw.split(b"\0", CAP * 2 + 1))
    for entry in fields:
        if len(entry) < 4:
            continue
        xy = entry[:2]
        before = next(fields, b"") if b"R" in xy or b"C" in xy else b""
        yield xy, os.fsdecode(entry[3:]), os.fsdecode(before)


def capture(root, project, raw, prior=None, relevant=()):
    root = Path(root)
    identity = physical(root)
    seen, changes = {}, {}
    limited = project.get("status_verified") is False
    conflicts = 0
    if raw is not None:
        if len(raw) > 256_000:
            limited = True
            raw = raw[:256_000].rpartition(b"\0")[0]
        for i, (xy, value, before) in enumerate(porcelain(raw)):
            if i >= CAP:
                limited = True
                break
            conflicts += int(xy in UNMERGED)
            name = relative(root, value)
            if name:
                changes[name] = (xy.decode("ascii", "replace"), relative(root, before))
    names = dict.fromkeys([*changes, *sorted(relevant)[:CAP], *((prior or {}).get("files", {}))])
    for key in names:
        if len(seen) == CAP:
            limited = True
            break
        name = relative(root, key)
        if name:
            data = stamp(root, name)
            if data is not None:
                xy, old = changes.get(name, ("", None))
                seen[name] = [xy, data, old]
    if physical(root) != identity:
        raise h.TransferError("Workspace changed during inspection. Retry in the original worktree.")
    return {"conflicts": conflicts, "path": str(root), "id": identity, "head": project.get("head"),
            "branch": project.get("branch"), "git": raw is not None, "files": seen, "limited": limited}


def compare(old, new, *, claude=(), codex=()):
    """Both agents must have fresh operation evidence in the same interval for a warning."""
    if old is not None:
        if old["id"] != new["id"] or old["path"] != new["path"]:
            raise h.TransferError("A different worktree occupies the saved path.")
    report = {}
    if new["limited"] or (old and old["git"] and not new["git"]):
        report["partial"] = True
    if old and old["git"] and new["git"]:
        for field in ("branch", "head"):
            if old[field] != new[field]:
                report[field + "_changed"] = True
    both = set(claude) & set(codex)
    for name, value in new["files"].items():
        if value[0].encode() in UNMERGED:
            kind = "git_conflict"
        elif not old or old["files"].get(name) == value:
            continue
        elif name not in old["files"] and (not value[0] or old["limited"] or not old["git"]):
            continue
        elif name in both:
            kind = "possible_overlap"
        elif name not in claude and name not in codex:
            kind = "external_or_unknown"
        else:
            continue
        report.setdefault(kind, []).append(name)
    hidden = new.get("conflicts", 0) - len(report.get("git_conflict", ()))
    if hidden > 0:
        report["hidden_conflicts"] = hidden
    return report


def operation_paths(root, db, after):
    """Bounded path references, not proof that a write succeeded."""
    found = set()
    for cwd, payload in db.execute(
            "SELECT cwd,body FROM records WHERE seq>? AND lane!='other' AND role='assistant' "
            "AND paths!='[]' ORDER BY seq DESC LIMIT 128", (after,)):
        if len(payload) > 65536:
            continue
        for block in json.loads(payload)["blocks"]:
            if block.get("kind") == "tool_use" and block.get("tool") in {"Edit", "Write", "MultiEdit"}:
                for name in block.get("files", ()):
                    path = relative(root, str(Path(cwd or root) / name))
                    if path:
                        found.add(path)
                        if len(found) == CAP:
                            return found
    return found


def notice(report):
    if not report:
        return ""
    fields = {"git_conflict": "Git conflicts", "possible_overlap": "Possible overlapping edits",
              "external_or_unknown": "Workspace changes with unknown authorship"}
    lines = []
    if report.get("hidden_conflicts"):
        lines.append(f"Additional Git conflicts (paths withheld) ({report['hidden_conflicts']})")
    for key, label in fields.items():
        names = report.get(key)
        if names:
            lines.append(f"{label} ({len(names)})")
    if report.get("branch_changed"):
        lines.append("Branch changed")
    if report.get("head_changed"):
        lines.append("HEAD changed")
    if report.get("partial"):
        lines.append("Partial workspace check")
    return ". ".join(lines) + ". Review before editing."


def evidence(report):
    result = {}
    for key in ("git_conflict", "possible_overlap", "external_or_unknown"):
        names = report.get(key, [])
        if names:
            result[key] = {"count": len(names)}
    if report.get("hidden_conflicts"):
        result["hidden_conflicts"] = report["hidden_conflicts"]
    for key in ("branch_changed", "head_changed", "partial"):
        if report.get(key):
            result[key] = True
    return result


def shared_paths(state):
    """A completed main turn separates edit intervals. An attempt alone does not."""
    pending = (state.get("return_pending") or {}).get("receipt")
    attempt = state.get("return_attempt") or {}
    if (pending and not state.get("return_failure") and pending == attempt.get("receipt")
            and attempt.get("prompt") and state.get("workspace_stop_v1") == attempt["prompt"]):
        return []
    return state.get("codex_paths_v1", [])
