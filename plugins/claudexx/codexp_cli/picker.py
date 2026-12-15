"""Metadata-only picker. No transcript is opened before an explicit selection."""

from collections import Counter
from datetime import datetime
import json
import sys
import unicodedata

from . import history as h
from .platform_paths import authorized_path, user_id


def index_metadata(path):
    if path.is_symlink() or not path.is_file():
        return {}
    info = path.stat()
    if info.st_uid != user_id() or info.st_nlink != 1 or info.st_size > 16_000_000:
        return {}
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    entries = index.get("entries", []) if isinstance(index, dict) else []
    if not isinstance(entries, list):
        return {}
    return {entry["sessionId"]: {key: entry.get(key) for key in ("customTitle", "title", "projectPath")}
            for entry in entries if isinstance(entry, dict) and isinstance(entry.get("sessionId"), str)}


def label(value, limit=120):
    if not isinstance(value, str):
        return ""
    return "".join(char for char in value[:limit] if unicodedata.category(char)[0] != "C").strip()


def sync_label(binding, info):
    if binding.get("pending_injection"):
        return "confirmation pending"
    if info is None:
        return "linked; source unavailable"
    previous = binding.get("source_snapshot") or {}
    identity = previous.get("file_id")
    size = previous.get("bytes")
    if identity and identity != [info.st_dev, info.st_ino]:
        return "linked; source replaced"
    if isinstance(size, int):
        if info.st_size > size:
            return "linked; source grew"
        if info.st_size < size:
            return "linked; source shrank"
        return "linked; same size, integrity unchecked"
    return "linked; freshness unchecked"


def known_directory(value, allowed_workspace):
    if not value:
        return None
    try:
        path = authorized_path(value, home_allowed=True)
        if path.is_relative_to(allowed_workspace):
            return label(str(path), 350)
    except (TypeError, ValueError, OSError):
        pass
    return None


def safe_title(value):
    return label(h.clean(value, Counter())) if isinstance(value, str) and len(value) <= 4096 else ""


def describe(sid, profile, root, allowed_workspace, *, metadata=None, info=None):
    metadata = metadata or {}
    entry = {"id": sid, "title": safe_title(metadata.get("customTitle") or metadata.get("title")),
             "opening": known_directory(metadata.get("projectPath"), allowed_workspace), "codex_cwd": None,
             "mtime": info.st_mtime if info else None, "source_available": info is not None,
             "agent": "Claude Code", "profile": profile.name, "projects": [], "thread": None,
             "state": "unlinked", "archive_bytes": None, "last_sync": None, "pending": [], "codex_title": ""}
    directory = root / "sessions" / sid
    try:
        h.private(root.parent, directory=True)
        h.private(root, directory=True)
        h.private(root / "sessions", directory=True)
        h.private(directory, directory=True)
        try:
            archive = h.private(directory / "history.sqlite3")
        except FileNotFoundError:
            pass
        else:
            entry["archive_bytes"] = archive.stat().st_size
            if not info:
                entry["state"] = "archived; unlinked"
        path = h.private(directory / "binding.json")
        if path.stat().st_nlink != 1:
            raise h.TransferError("Unexpected link to binding metadata")
        bound = json.loads(path.read_text(encoding="utf-8"))
        if (not isinstance(bound, dict) or bound.get("uuid") != sid
                or bound.get("profile_id", root.name) != root.name
                or bound.get("origin_profile", str(profile)) != str(profile)):
            raise h.TransferError("Unmatched session binding")
        entry["thread"] = h.session_id(bound.get("thread_id"))
        entry["state"] = sync_label(bound, info)
        entry["opening"] = entry["opening"] or known_directory(bound.get("opening"), allowed_workspace)
        entry["codex_cwd"] = known_directory(bound.get("codex_cwd"), allowed_workspace)
        entry["title"] = entry["title"] or safe_title(bound.get("claude_title"))
        entry["codex_title"] = safe_title(bound.get("codex_title"))
        entry["projects"] = [project_root for project in bound.get("projects", []) if isinstance(project, dict)
                             and (project_root := known_directory(project.get("root"), allowed_workspace))]
        sync = bound.get("last_sync")
        if isinstance(sync, dict) and sync.get("direction") in {"claude-to-codex", "codex-to-claude"}:
            entry["last_sync"] = {"direction": sync["direction"], "at": label(sync.get("at"), 40)}
        if bound.get("pending_injection"):
            entry["pending"].append("forward confirmation")
        if bound.get("return_pending"):
            attempted = bound.get("return_attempt") or bound.get("return_served")
            failure = bound.get("return_failure")
            if failure:
                entry["pending"].append("Claude turn stopped; use /to-claude --retry")
            else:
                entry["pending"].append("Claude delivery unconfirmed" if attempted else "Claude update queued")
        if entry["state"] == "linked; source grew":
            entry["pending"].append("source grew; eligibility unchecked")
    except FileNotFoundError:
        pass
    except (KeyError, OSError, TypeError, ValueError, AttributeError, h.TransferError):
        entry["state"] = "binding unavailable"
    return entry


def sessions(profile, root, allowed_workspace):
    projects = h.profile_projects(profile)
    candidates = {}
    duplicates = set()
    for folder in projects.iterdir():
        if folder.is_symlink() or not folder.is_dir():
            continue
        metadata = index_metadata(folder / "sessions-index.json")
        for path in folder.glob("*.jsonl"):
            try:
                sid = h.session_id(path.stem)
                h.validate_source(path, sid, projects)
                info = path.lstat()
            except (OSError, h.TransferError):
                continue
            if sid in candidates:
                duplicates.add(sid)
                continue
            candidates[sid] = describe(sid, profile, root, allowed_workspace, metadata=metadata.get(sid), info=info)
    try:
        h.private(root.parent, directory=True)
        h.private(root, directory=True)
        directories = h.private(root / "sessions", directory=True).iterdir()
        for directory in directories:
            try:
                sid = h.session_id(directory.name)
            except h.TransferError:
                continue
            if sid not in candidates:
                entry = describe(sid, profile, root, allowed_workspace)
                if entry["archive_bytes"] is not None and entry["state"] != "binding unavailable":
                    candidates[sid] = entry
    except (FileNotFoundError, h.TransferError):
        pass
    return sorted((entry for key, entry in candidates.items() if key not in duplicates),
                  key=lambda entry: (-(entry["mtime"] or 0), entry["id"]))


def matched(candidates, search):
    term = search.casefold()
    return [entry for entry in candidates if term in " ".join(
        [entry["id"], entry["thread"] or "", entry["title"], entry["codex_title"],
         entry["opening"] or "", entry["codex_cwd"] or "", *entry["projects"]]).casefold()]


def session_summary(entry):
    title = entry["title"] or (entry["codex_title"] + " (Codex)" if entry["codex_title"] else "Title unavailable")
    updated = (datetime.fromtimestamp(entry["mtime"]).astimezone().strftime("%Y-%m-%d %H:%M %Z")
               if entry["mtime"] is not None else "Source activity unavailable")
    thread = f" · Codex {entry['thread'][:8]}" if entry["thread"] else ""
    return f"Claude {entry['id'][:8]}{thread}  {updated}  {title}  [{label(entry['profile'])} / {entry['state']}]"


def session_details(entry):
    detail = ["Opening " + (entry["opening"] or "unavailable")]
    if entry["thread"] and (not entry["codex_cwd"] or entry["codex_cwd"] != entry["opening"]):
        detail.append("Codex directory " + (entry["codex_cwd"] or "unavailable"))
    if entry["projects"]:
        detail.append("Previously verified " + ", ".join(entry["projects"]))
    if entry["thread"]:
        sync = entry["last_sync"]
        detail.append(f"Last confirmed sync {sync['direction']} · {sync['at']}" if sync else "Last confirmed sync unavailable")
    if entry["pending"]:
        detail.append("Pending " + ", ".join(entry["pending"]))
    if entry["archive_bytes"] is not None:
        detail.append(f"Private archive {entry['archive_bytes']:,} bytes")
    return " | ".join(detail)


def choose(candidates, *, get=input, output=None):
    if output is None:
        output = sys.stderr
    if not candidates:
        raise h.TransferError("No unambiguous Claude sessions were found in this profile.")
    filtered = candidates
    offset = 0
    size = 10
    while True:
        page = filtered[offset:offset + size]
        print(f"Claude Code sessions ({len(filtered)} matches)", file=output)
        for number, item in enumerate(page, 1):
            print(f"{number:2}  {session_summary(item)}", file=output)
            print("    " + session_details(item), file=output)
        print("Number to open, /search, n/p for pages, q to quit. ", file=output, end="", flush=True)
        try:
            choice = get().strip()
        except (EOFError, KeyboardInterrupt):
            return None
        if choice == "q":
            return None
        if choice == "n" and offset + size < len(filtered):
            offset += size
        elif choice == "p":
            offset = max(0, offset - size)
        elif choice.startswith("/"):
            filtered = matched(candidates, choice[1:].strip())
            offset = 0
        elif choice.isascii() and choice.isdecimal() and len(choice) <= 2 and 1 <= int(choice) <= len(page):
            return page[int(choice) - 1]["id"]
