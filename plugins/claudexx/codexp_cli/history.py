"""Private, read-only ingestion of one selected Claude transcript."""

import collections
import contextlib
import hashlib
import io
from itertools import zip_longest
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import tempfile
import time
from typing import NamedTuple
import uuid

from .platform_paths import (TransferError, acquire_lock, authorized_path, default_state, is_wsl,
                             require_guest_mount, require_wsl_guest_path, try_exclusive_lock, user_id)
from . import provenance
from .provenance import is_bridge_text, is_lookup_command

if sys.platform == "win32":
    from . import windows_files as win
else:
    win = None

ROOT = default_state()
PROJECTS = Path.home()
PROFILE = None
PROFILE_IDENTITY = None


def require_profile(profile):
    if profile is None:
        raise TransferError("Select an isolated Claude profile with --profile-dir or install one.")
    try:
        return require_wsl_guest_path(authorized_path(profile))
    except ValueError as exc:
        raise TransferError(str(exc)) from exc


def private(path, directory=False):
    if win:
        with win.private_root(path) if directory else win.private_file(path):
            return path
    require_wsl_guest_path(path)
    mode = path.lstat()
    right_type = stat.S_ISDIR(mode.st_mode) if directory else stat.S_ISREG(mode.st_mode)
    if not right_type or mode.st_uid != user_id() or mode.st_mode & 0o077:
        raise TransferError("Área privada com tipo, proprietário ou permissões inesperados.")
    if not directory and mode.st_nlink != 1:
        raise TransferError("A private state file has more than one filesystem link.")
    return path


def private_dir(path):
    if win:
        with win.private_root(path, create=True):
            return path
    require_wsl_guest_path(path)
    path.mkdir(mode=0o700, exist_ok=True)
    return private(path, directory=True)


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_json(path, value):
    if win:
        data = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        win.atomic_write(path, data)
        return
    require_wsl_guest_path(path.parent)
    if path.exists() or path.is_symlink():
        private(path)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".state-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(value, file, ensure_ascii=False, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        if path.exists() or path.is_symlink():
            private(path)
        os.replace(temporary, path)
        sync_dir(path.parent)
    finally:
        Path(temporary).unlink(missing_ok=True)


@contextlib.contextmanager
def locked(directory, *, wait=0, on_wait=None):
    path = directory / "lock"
    with contextlib.ExitStack() as stack:
        try:
            if win:
                stack.enter_context(win.locked_file(path, wait=wait, on_wait=on_wait))
            else:
                flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW
                guest = is_wsl()
                if guest:
                    root = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                    stack.callback(os.close, root)
                    require_guest_mount(root)
                    descriptor = os.open(path.name, flags, 0o600, dir_fd=root)
                else:
                    descriptor = os.open(path, flags, 0o600)
                lock = stack.enter_context(os.fdopen(descriptor, "r+"))
                private(path)
                if guest:
                    require_guest_mount(lock.fileno())
                acquire_lock(lambda: try_exclusive_lock(lock), wait=wait, on_wait=on_wait)
        except BlockingIOError as exc:
            raise TransferError("This transfer or its linked Codex session is still in use.") from exc
        yield


def session_id(value):
    try:
        canonical = str(uuid.UUID(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise TransferError("UUID de sessão inválido.") from exc
    if canonical != value:
        raise TransferError("Use o UUID completo, na forma canônica shown by Claude Code.")
    return canonical


def profile_projects(profile=None):
    profile = require_profile(profile if profile is not None else PROFILE)
    if not profile.is_dir():
        raise TransferError("The isolated profile directory was not found.")
    projects = require_profile(profile / "projects")
    if not projects.is_dir():
        raise TransferError("The Claude projects directory was not found.")
    return projects


def validate_source(source, sid, root):
    if source.name != f"{sid}.jsonl" or (not win and source.parent.parent != root):
        raise TransferError("A transcrição não corresponde ao UUID e ao perfil autorizados.")
    source = require_profile(source)
    try:
        if win:
            with win.source_stream(source, projects_root=root):
                return source
        mode = source.lstat()
    except PermissionError as exc:
        raise TransferError("The transcript does not match the selected Claude profile.") from exc
    except FileNotFoundError:
        raise TransferError("A transcrição da sessão ainda não está disponível.") from None
    if not stat.S_ISREG(mode.st_mode) or mode.st_uid != user_id() or mode.st_nlink != 1:
        raise TransferError("Tipo, propriedade ou vínculo da transcrição inesperado.")
    return source


def find_source(sid, profile=None):
    profile = require_profile(profile if profile is not None else PROFILE)
    projects = require_profile(profile / "projects")
    if not projects.exists() and not projects.is_symlink():
        return None
    root = profile_projects(profile)
    matches = []
    for project in root.iterdir():
        if project.is_symlink() or not project.is_dir():
            continue
        source = project / f"{sid}.jsonl"
        if source.exists() or source.is_symlink():
            matches.append(validate_source(source, sid, root))
    if len(matches) > 1:
        raise TransferError("O mesmo UUID aparece em mais de um arquivo do perfil pessoal.")
    return matches[0] if matches else None


class SourceSnapshot(NamedTuple):
    st_dev: int
    st_ino: int
    st_size: int
    st_mtime_ns: int
    st_ctime_ns: int


@contextlib.contextmanager
def source_file(source, sid, profile):
    profile = require_profile(profile if profile is not None else PROFILE)
    if win:
        with win.pinned_directory(profile) as (handle, _):
            if PROFILE_IDENTITY is not None and win.directory_identity(handle) != PROFILE_IDENTITY:
                raise TransferError("The selected Windows profile changed before reading its transcript.")
            root = profile_projects(profile)
            source = validate_source(source, sid, root)
            with win.source_stream(source, projects_root=root) as (file, identity):
                info = os.fstat(file.fileno())
                yield file, SourceSnapshot(identity.volume, identity.index, info.st_size,
                                           info.st_mtime_ns, info.st_ctime_ns)
        return
    root = profile_projects(profile)
    validate_source(source, sid, root)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    root_fd = os.open(root, flags)
    try:
        project_fd = os.open(source.parent.name, flags, dir_fd=root_fd)
        try:
            fd = os.open(source.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=project_fd)
            with os.fdopen(fd, "rb") as file:
                inode = os.fstat(file.fileno())
                if (not stat.S_ISREG(inode.st_mode) or inode.st_nlink != 1
                        or inode.st_uid != user_id()):
                    raise TransferError("A transcrição mudou durante a abertura.")
                if is_wsl():
                    require_guest_mount(file.fileno())
                yield file, inode
        finally:
            os.close(project_fd)
    finally:
        os.close(root_fd)


SENSITIVE_PATH = re.compile(
    r"(?i)(?:^|[/\\\s\"'])"
    r"(?:\.env(?:[.\w-]*)?|\.claude(?:\.json|-personal)?|\.ssh|\.aws|\.gnupg"
    r"|\.npmrc|\.netrc|\.git-credentials|\.pypirc|\.docker|keychains?"
    r"|credentials?(?:[.\w-]*)?|secrets?(?:[.\w-]*)?|id_(?:rsa|ed25519|ecdsa)(?:[.\w-]*)?"
    r"|[^/\\\s\"']+\.(?:p12|pfx|pem|key))(?=$|[/\\\s\"':,;])"
)
PRIVATE_KEY = re.compile(r"-----BEGIN [^-\n]{0,80}(?:PRIVATE KEY|CREDENTIALS)-----", re.I)
SECRET = re.compile(
    r"(?ix)\b(?:sk-(?:ant-|proj-)?[a-z0-9_-]{12,}|"
    r"gh[pousr]_[a-z0-9]{12,}|github_pat_[a-z0-9_]{12,}|xox[baprs]-[a-z0-9-]{12,}|"
    r"(?:AKIA|ASIA)[A-Z0-9]{16}|eyJ[a-z0-9_-]{8,}\.[a-z0-9_-]{8,}\.[a-z0-9_-]{8,})\b"
    r"|https?://[^/\s:@]+:[^/\s@]+@[^/\s]+"
    r"|\bBearer\s+[^\s,;\"']{6,}"
)
FIELD_ASSIGNMENT = re.compile(r"(?<![\w-])([\w-]+)[\x22\x27]?\s*[:=]\s*")
SENSITIVE_FIELD_NAME = re.compile(
    r"api[_-]?key|password|passwd|secret|access[_-]?token|refresh[_-]?token|"
    r"oauth[_-]?token|auth[_-]?token|authorization|cookie|credentials?|"
    r"private[_-]?key|client[_-]?secret", re.I)
FIELD_MARKERS = ("key", "pass", "secret", "token", "auth", "cookie", "credential")
SECRET_MARKERS = ("sk-", "ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_", "xox",
                  "akia", "asia", "eyj", "://", "bearer")
SENSITIVE_COMMAND = re.compile(
    r"(?i)(?:^|[\s;&|])(?:printenv|env|set|export|security|op|pass|keychain|"
    r"aws\s+configure\s+export-credentials)(?:$|[\s;&|])"
)
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
UNSUITABLE = re.compile(r"(?i)\b(?:racioc[ií]nio privado|hidden chain[- ]of[- ]thought)\s*:")
ASCII_CONTROL = dict.fromkeys((*range(0, 9), *range(11, 32), 127))


def redact_fields(text):
    # Each candidate key is entered once, even in a huge hyphenated word.
    # A matched key obscures the remainder of its value line, as before.
    parts = []
    start = 0
    for match in FIELD_ASSIGNMENT.finditer(text):
        if match.start() < start or not SENSITIVE_FIELD_NAME.search(match[1]):
            continue
        end = text.find("\n", match.end())
        end = len(text) if end < 0 else end
        begin = match.end()
        if match.end() == end:
            # Match the old expression's backtracking for a whitespace-only value.
            while begin > match.end(1) and text[begin - 1] == "\n":
                begin -= 1
            if begin == match.end(1) or not text[begin - 1].isspace():
                continue
            begin -= 1
            end = text.find("\n", begin)
            end = len(text) if end < 0 else end
        parts.extend((text[start:begin], "[valor omitido]"))
        start = end
    if not parts:
        return text, 0
    parts.append(text[start:])
    return "".join(parts), (len(parts) - 1) // 2


def clean(text, stats):
    if not isinstance(text, str):
        return ""
    ascii_text = text.isascii()
    lowered = text.lower() if ascii_text else None
    private = (lowered is None or "-----begin " in lowered) and PRIVATE_KEY.search(text)
    unsuitable = ((lowered is None or "raciocinio privado" in lowered or "hidden chain" in lowered)
                  and UNSUITABLE.search(text))
    if private or unsuitable:
        stats["bloco privado ou credencial"] += 1
        return "[bloco privado omitido]"
    if ascii_text:
        clean_text = text.translate(ASCII_CONTROL)
        if len(clean_text) != len(text):
            lowered = clean_text.lower()
        text = clean_text
    else:
        text = CONTROL.sub("", text)
    # Exact negative checks for ASCII. Unicode still uses the original
    # case-insensitive patterns, including their Unicode case equivalents.
    if lowered is None or any(marker in lowered for marker in SECRET_MARKERS):
        text, count = SECRET.subn("[credencial omitida]", text)
        stats["credencial reconhecida"] += count
    if lowered is None or any(marker in lowered for marker in FIELD_MARKERS):
        text, count = redact_fields(text)
        stats["campo sensível"] += count
    return text


def identifier(value):
    if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", value):
        return value
    return None


def disk_path(value):
    if isinstance(value, str) and len(value) <= 4096 and not CONTROL.search(value) and not SENSITIVE_PATH.search(value):
        return value
    return None


def tool_details(block, stats):
    inputs = block.get("input")
    if not isinstance(inputs, dict):
        inputs = {}
    paths = []
    sensitive = False
    for name in ("file_path", "file", "path", "cwd", "workdir", "notebook_path", "directory"):
        value = inputs.get(name)
        if isinstance(value, str) and SENSITIVE_PATH.search(value):
            sensitive = True
        path = disk_path(value)
        if path:
            paths.append(path)
    command = inputs.get("command")
    if isinstance(command, str) and (SENSITIVE_PATH.search(command) or SENSITIVE_COMMAND.search(command)):
        sensitive = True
    if sensitive:
        stats["operação sensível"] += 1
        return "[detalhes de operação sensível omitidos]", [], True
    description = clean(inputs.get("description"), stats)
    lines = [text for text in (description, clean(command, stats)) if text.strip()]
    return "\n".join(lines), paths, False


def safe_blocks(contents, stats, sensitive_tools, timings=None, *, tool_counts=None):
    blocks = [{"type": "text", "text": contents}] if isinstance(contents, str) else contents
    if not isinstance(blocks, list):
        return [], []
    safe = []
    paths = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "text":
            started = time.perf_counter_ns()
            raw = block.get("text")
            value = clean(raw, stats)
            if timings is not None:
                timings["Sensitive data filtering"] += time.perf_counter_ns() - started
            # Keep v1's wire-envelope exclusion for row numbering only.
            # An envelope exposed by filtering is masked after the v1 hash.
            if is_bridge_text(raw):
                stats["entrada de continuidade omitida"] += 1
                continue
            if value.strip():
                safe.append({"kind": "text", "text": value})
        elif kind == "tool_use":
            tool_id = identifier(block.get("id"))
            # An excluded lookup still invalidates uniqueness. Count its
            # structural ID only, without retaining its command or output.
            if tool_id and tool_counts is not None:
                tool_counts[tool_id] += 1
            inputs = block.get("input")
            if isinstance(inputs, dict) and is_lookup_command(inputs.get("command")):
                if tool_id:
                    sensitive_tools[tool_id] = True
                stats["consulta de continuidade omitida"] += 1
                continue
            started = time.perf_counter_ns()
            details, files, sensitive = tool_details(block, stats)
            if timings is not None:
                timings["Sensitive data filtering"] += time.perf_counter_ns() - started
            if tool_id:
                sensitive_tools[tool_id] = sensitive
            name = identifier(block.get("name")) or "ferramenta"
            safe.append({"kind": kind, "id": tool_id, "tool": name, "text": details, "files": files})
            paths.extend(files)
        elif kind == "tool_result":
            tool_id = identifier(block.get("tool_use_id"))
            if tool_id and tool_counts is not None:
                tool_counts[tool_id] += 1
            result = block.get("content")
            if isinstance(result, list):
                result = "\n".join(part["text"] for part in result if isinstance(part, dict)
                                   and part.get("type") == "text" and isinstance(part.get("text"), str))
            sensitivity = sensitive_tools.get(tool_id)
            if sensitivity is None or sensitivity:
                result = "[resultado omitido por origem sensível ou não verificada]"
                stats["resultado de ferramenta sem origem segura"] += 1
            started = time.perf_counter_ns()
            text = clean(result, stats)
            if timings is not None:
                timings["Sensitive data filtering"] += time.perf_counter_ns() - started
            safe.append({"kind": kind, "tool_use_id": tool_id, "error": block.get("is_error") is True,
                         "text": text})
        else:
            stats["bloco privado, anexo ou tipo não elegível"] += 1
    return safe, paths


SCHEMA = """
CREATE TABLE records (
  seq INTEGER PRIMARY KEY, message_id TEXT, parent_id TEXT, logical_parent TEXT,
  timestamp TEXT, role TEXT, branch TEXT, lane TEXT, cwd TEXT,
  paths TEXT, body TEXT, digest TEXT, source_end INTEGER
);
CREATE INDEX record_id ON records(message_id);
CREATE INDEX record_lane ON records(lane, seq);
CREATE TABLE links (
  id TEXT PRIMARY KEY, parent TEXT, logical_parent TEXT, kind TEXT,
  first_offset INTEGER, last_offset INTEGER
) WITHOUT ROWID;
CREATE INDEX link_updates ON links(last_offset);
CREATE TABLE tool_safety (id TEXT PRIMARY KEY, sensitive INTEGER NOT NULL) WITHOUT ROWID;
CREATE TABLE metadata (data TEXT NOT NULL);
"""


def content_text(blocks):
    return "\n\n".join(block["text"] for block in blocks if block["text"])


def lineage(db, leaf, old_leaf=None):
    """Walk only relationships. A verified append can stop at the old leaf."""
    visited = set()
    rows = []
    before_compaction = False
    while leaf and leaf not in visited:
        if leaf == old_leaf:
            return rows, "before_compaction" if before_compaction else "active", True
        node = db.execute("SELECT parent, logical_parent, kind FROM links WHERE id=?", (leaf,)).fetchone()
        if node is None:
            return rows, None, False
        visited.add(leaf)
        parent, logical_parent, kind = node
        if kind == "compact":
            before_compaction = True
        rows.append(("before_compaction" if before_compaction else "active", leaf))
        leaf = (logical_parent or parent) if kind == "compact" else parent
    return rows, None, not bool(leaf)


LANE_UPDATE = "UPDATE records INDEXED BY record_id SET lane=? WHERE message_id=? AND lane='other'"


def mark_lanes(db, leaf, graph_linked, prior):
    if not graph_linked:
        db.execute("UPDATE records SET lane='unlinked' WHERE lane!='unlinked'")
        return True
    old_leaf = None
    if prior and prior.get("graph_linked") and prior.get("graph_complete"):
        changed = db.execute("SELECT 1 FROM links WHERE last_offset>? AND first_offset<=? LIMIT 1",
                             (prior["checkpoint"], prior["checkpoint"])).fetchone()
        if changed is None:
            old_leaf = prior.get("leaf")
    updates, prefix, complete = lineage(db, leaf, old_leaf)
    if prefix == "before_compaction":
        # The new compact boundary changes only the previously active suffix.
        db.execute("UPDATE records SET lane='before_compaction' WHERE lane='active'")
    elif not prefix:
        db.execute("UPDATE records SET lane='other' WHERE lane IN ('active', 'before_compaction')")
        if prior and not prior.get("graph_linked"):
            db.execute("UPDATE records SET lane='other' WHERE lane='unlinked' AND message_id IS NOT NULL")
    # SQLite otherwise prefers record_lane, rescanning most of the remaining
    # inactive records for every message instead of looking up that UUID.
    db.executemany(LANE_UPDATE, updates)
    return complete


def metadata(db):
    return json.loads(db.execute("SELECT data FROM metadata").fetchone()[0])


@contextlib.contextmanager
def existing_archive(path, *, writable=False):
    if not win:
        private(path)
        for suffix in ("-journal", "-wal", "-shm"):
            try:
                private(path.with_name(path.name + suffix))
            except FileNotFoundError:
                pass
    pin = win.private_file(path) if win else contextlib.nullcontext()
    mode = "rw" if writable else "ro"
    with pin, contextlib.closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=5)) as db:
        yield db


@contextlib.contextmanager
def read_archive(path):
    with existing_archive(path) as db:
        db.row_factory = sqlite3.Row
        db.create_function("fold", 1, str.casefold, deterministic=True)
        db.create_function("fold_body", 1, folded_body, deterministic=True)
        yield db


def archive_report(archive, sid, *, recover=False):
    if not archive.exists() and not archive.is_symlink():
        return None
    try:
        with read_archive(archive) as db:
            report = metadata(db)
    except sqlite3.OperationalError as exc:
        # A terminated writer can leave a hot rollback journal. Only the
        # writable ingest path may let SQLite recover its own committed state.
        code = getattr(exc, "sqlite_errorcode", None)
        rollback_error = getattr(sqlite3, "SQLITE_READONLY_ROLLBACK", 776)
        is_hot = code == rollback_error or (code is None and str(exc) == "attempt to write a readonly database")
        if not recover or not is_hot:
            raise
        journal = archive.with_name(archive.name + "-journal")
        private(journal)
        with existing_archive(archive, writable=True) as db:
            report = metadata(db)
    if report.get("uuid") != sid:
        raise TransferError("Private archive UUID does not match the selected session.")
    return report


SCAN_VERSION = 1
# A previous reader must reconstruct native lanes on rollback, even when
# the transcript has not changed. Ordinary archives keep their old version.
SEGMENT_SCAN_VERSION = 2
CHUNK_BYTES = 4 * 1024 * 1024
LINK_SQL = """INSERT INTO links VALUES (?,?,?,?,?,?)
ON CONFLICT(id) DO UPDATE SET parent=excluded.parent, logical_parent=excluded.logical_parent,
kind=excluded.kind, last_offset=excluded.last_offset"""


def hash_prefix(file, limit, progress, label):
    hasher = hashlib.sha256()
    try:
        fd = file.fileno()
    except (AttributeError, io.UnsupportedOperation):
        fd = None
    pread = fd is not None and win is None
    if not pread:
        file.seek(0)
    done = 0
    if progress:
        progress.stage(label, total=limit)
        start = time.perf_counter_ns()
    while done < limit:
        amount = min(CHUNK_BYTES, limit - done)
        # A buffered seek can replay stale bytes after another writer modifies
        # the file in place. Verify the descriptor, not BufferedReader's cache.
        chunk = os.pread(fd, amount, done) if pread else file.read(amount)
        if not chunk:
            raise TransferError("The transcript shrank while its prefix was being verified.")
        hasher.update(chunk)
        done += len(chunk)
        if progress:
            progress.counts["verified_bytes"] += len(chunk)
            progress.update(bytes=done)
    if progress:
        progress.add_time("Source integrity checks", time.perf_counter_ns() - start)
    if fd is not None:
        file.seek(0, os.SEEK_END)
        file.seek(limit)
    return hasher


def source_identity(source):
    if win:
        with win.source_stream(source) as (_, identity):
            return identity
    info = source.stat(follow_symlinks=False)
    return (info.st_dev, info.st_ino) if stat.S_ISREG(info.st_mode) else None


def stable_source(file, source, inode, checkpoint, expected, progress, *, committing=False):
    after = os.fstat(file.fileno())
    identity = (inode.st_dev, inode.st_ino)
    if (source_identity(source) != identity
            or after.st_size < inode.st_size
            or (after.st_size == inode.st_size and
                (after.st_mtime_ns, after.st_ctime_ns) != (inode.st_mtime_ns, inode.st_ctime_ns))):
        raise TransferError("The transcript was replaced or rewritten while reading. The prior archive is preserved.")
    if not (committing or win or after.st_size > inode.st_size):
        return
    # File timestamps can coincide across writes or be updated after a writer
    # closes. Verify the consumed bytes when publishing any new checkpoint.
    rechecked = hash_prefix(file, checkpoint, progress, "Verifying the transcript snapshot")
    if progress:
        progress.counts["full_reads" if checkpoint == inode.st_size else "partial_reads"] += 1
    if rechecked.hexdigest() != expected:
        raise TransferError("The transcript changed during byte verification. The prior archive is preserved.")
    final = os.fstat(file.fileno())
    if (source_identity(source) != identity
            or final.st_size < after.st_size or (final.st_size == after.st_size and
               (final.st_mtime_ns, final.st_ctime_ns) != (after.st_mtime_ns, after.st_ctime_ns))):
        raise TransferError("The transcript changed during prefix verification. The prior archive is preserved.")


def confirm_prefix(old_path, new_db, progress, *, projection=False, equivalent=False):
    """Validate all legacy identities and prove an optional no-op upgrade."""
    if progress:
        progress.stage("Comparing the preserved history")
        started = time.perf_counter_ns()
    columns = "digest,*" if equivalent else ("digest,body,branch" if projection else "digest")
    with (read_archive(old_path) as old,
          contextlib.closing(old.execute(f"SELECT {columns} FROM records ORDER BY seq")) as previous,
          contextlib.closing(new_db.execute(f"SELECT {columns} FROM records ORDER BY seq")) as current):
        for row in previous:
            following = current.fetchone()
            if (following is None or following[0] != row[0]
                    or (projection and tuple(following) != tuple(row))):
                raise TransferError("The source no longer matches preserved history. The prior archive is preserved.")
            if equivalent and tuple(following) != tuple(row):
                equivalent = False
        if equivalent and current.fetchone() is not None:
            equivalent = False
        if equivalent:
            for query in ("SELECT * FROM links ORDER BY id", "SELECT * FROM tool_safety ORDER BY id"):
                with contextlib.closing(old.execute(query)) as left, contextlib.closing(new_db.execute(query)) as right:
                    if any(a != b for a, b in zip_longest(map(tuple, left), map(tuple, right))):
                        equivalent = False
                        break
    if progress:
        progress.add_time("Archive consistency", time.perf_counter_ns() - started)
    return equivalent


def save_report(db, report, progress, exists):
    if progress:
        progress.stage("Committing the private archive")
        started = time.perf_counter_ns()
    data = json.dumps(report, ensure_ascii=False)
    if exists:
        db.execute("UPDATE metadata SET data=?", (data,))
    else:
        db.execute("INSERT INTO metadata VALUES (?)", (data,))
    db.commit()
    if progress:
        progress.add_time("Archive persistence", time.perf_counter_ns() - started)


def _compact_path(file, report, binding, boundary, anchor):
    """Prove one missing logical edge from Claude's two automatic-compaction inventories."""
    size = (binding.get("source_snapshot") or {}).get("bytes")
    if type(size) is not int or not 0 < size <= report["checkpoint"]:
        return
    file.seek(0)
    digest = hashlib.sha256()
    nodes = {}
    segment = inventories = None
    offset = 0
    while offset < report["checkpoint"]:
        raw = file.readline(min(32 * 1024 * 1024, report["checkpoint"] - offset))
        if not raw.endswith(b"\n"):
            return
        digest.update(raw)
        offset += len(raw)
        if offset == size:
            if digest.hexdigest() != binding.get("revision"):
                return
        elif offset - len(raw) < size < offset:
            return
        try:
            row = json.loads(raw)
        except (ValueError, RecursionError):
            return
        if not isinstance(row, dict) or not isinstance(row.get("type"), str):
            return
        role = row["type"]
        if not role:
            return
        if "uuid" not in row and role not in ("assistant", "user"):
            continue
        mid = identifier(row.get("uuid"))
        parent = row.get("parentUuid")
        logical = row.get("logicalParentUuid")
        # Never mistake an excluded node for an absent one. A second definition
        # of an ID cannot be resolved by trusting the later physical line.
        if (not mid or mid in nodes or len(nodes) >= 250_000 or "parentUuid" not in row
                or row.get("sessionId") != report["uuid"] or row.get("isSidechain") or row.get("teamName")
                or (parent is not None and not identifier(parent))
                or (logical is not None and not identifier(logical))):
            return
        compact = role == "system" and row.get("subtype") in ("compact_boundary", "microcompact_boundary")
        if not compact and (logical is not None or role == "compact"):
            return
        if mid == boundary:
            data = row.get("compactMetadata")
            if (not compact or row["subtype"] != "compact_boundary" or parent is not None
                    or not logical or not isinstance(data, dict) or data.get("trigger") != "auto"
                    or data.get("isPartial") or data.get("partial") or data.get("direction")):
                return
            segment = data.get("preservedSegment")
            inventories = data.get("preservedMessages")
        if mid == anchor and (role != "user" or row.get("isCompactSummary") is not True or parent != boundary):
            return
        nodes[mid] = (len(nodes), (logical or parent) if compact else parent, compact)

    if (digest.hexdigest() != report["sha256"] or not isinstance(segment, dict)
            or not isinstance(inventories, dict) or segment.get("anchorUuid") != anchor
            or inventories.get("anchorUuid") != anchor or anchor not in nodes):
        return
    kept, full = inventories.get("uuids"), inventories.get("allUuids")
    index, missing, _ = nodes[boundary]
    if (not isinstance(kept, list) or not isinstance(full, list) or not 0 < len(kept) < len(full) <= 4096
            or not all(identifier(mid) for mid in full) or len(set(full)) != len(full)
            or full[-1] != missing or missing in nodes or [mid for mid in full if mid in nodes] != kept
            or kept[0] != segment.get("headUuid") or kept[-1] != segment.get("tailUuid")
            or index < len(kept) or nodes[anchor][0] != index + 1
            or any(nodes[mid][0] != i or nodes[mid][2] for i, mid in enumerate(kept, index - len(kept)))):
        return

    # Physical membership alone never selects a row. Follow the active summary
    # backwards and only include actual ancestors of the retained tail.
    link = report["leaf"]
    upper = len(nodes)
    ancestors = []
    while link:
        if link not in nodes or nodes[link][0] >= upper:
            return
        upper, parent, _ = nodes[link]
        if upper < index:
            ancestors.append(link)
        link = kept[-1] if link == boundary else parent
    if kept[0] in ancestors:
        return ancestors


def _segment_stamp(binding, revision, size):
    identity = [binding.get(key) for key in ("uuid", "thread_id", "profile_id", "origin_profile",
                                             "task_id", "cwd", "codex_home")]
    return hashlib.sha256(json.dumps([identity, revision, size], sort_keys=True).encode()).hexdigest()


def check_segment_binding(report, binding):
    if not report or report.get("scan_version") != SEGMENT_SCAN_VERSION:
        return
    # The first stamp covers a retry before injection, the second a successful
    # checkpoint (including explicit recovery of an uncertain injection).
    if binding and binding.get("delivered") and binding.get("uuid") == report["uuid"]:
        size = (binding.get("source_snapshot") or {}).get("bytes")
        stamp = _segment_stamp(binding, binding.get("revision"), size)
        stamps = report.get("verified_segment")
        if isinstance(stamps, list) and len(stamps) == 2 and stamp in stamps:
            return
    raise TransferError("The recovered compaction belongs to a different transfer. Keep the original binding.")


def needs_segment_check(report, binding):
    return bool(report.get("graph_complete") is False and not report.get("verified_segment")
                and binding and binding.get("uuid") == report["uuid"] and binding.get("thread_id")
                and binding.get("delivered") and not binding.get("pending_injection"))


def protected_markers(binding):
    """Verify source positions even when only their attached quote was sent."""
    protected = {}
    for field in ("delivered", "uncertain_markers", "quote_anchors"):
        for key, value in binding.get(field, {}).items():
            if protected.setdefault(int(key), value) != value:
                raise TransferError("Tracked excerpts disagree about the source. Keep the original binding.")
    return protected


def recover_segment(file, db, report, binding):
    if not needs_segment_check(report, binding):
        return
    protected = protected_markers(binding)
    active = markers(db, protected)
    missing = protected.keys() - active.keys()
    if not missing or (active | off_path_markers(db, missing)) != protected:
        return
    path, _, complete = lineage(db, report["leaf"])
    if complete or len(path) < 2:
        return
    boundary, anchor = path[-1][1], path[-2][1]
    ancestors = _compact_path(file, report, binding, boundary, anchor)
    if not ancestors:
        return
    ids = set(ancestors)
    recovered = {seq for seq, mid in db.execute("SELECT seq,message_id FROM records WHERE lane='other'")
                 if seq in missing and mid in ids}
    if recovered != missing:
        return
    db.executemany(LANE_UPDATE, [("before_compaction", mid) for mid in ancestors])
    # Keep graph_complete false. Any append must re-evaluate the native
    # parent first, including late arrivals and changes to the active branch.
    report["scan_version"] = SEGMENT_SCAN_VERSION
    report["verified_segment"] = [
        _segment_stamp(binding, binding["revision"], binding["source_snapshot"]["bytes"]),
        _segment_stamp(binding, report["sha256"], report["source_bytes"]),
    ]


def parse_source(file, snapshot_bytes, db, sid, *, binding=None, **options):
    reader = io.BufferedReader(file) if win else file
    try:
        report = convert(reader, snapshot_bytes, db, sid, **options)
        recover_segment(reader, db, report, binding)
        return report
    finally:
        if win:
            reader.detach()


@contextlib.contextmanager
def staged_archive(directory):
    identity = None
    if win:
        temporary = directory / f".archive-{uuid.uuid4().hex}"
        identity = win.new_private_file(temporary)
    else:
        fd, name = tempfile.mkstemp(dir=directory, prefix=".archive-")
        os.close(fd)
        temporary = Path(name)
    try:
        yield temporary, identity
    finally:
        temporary.unlink(missing_ok=True)
        temporary.with_name(temporary.name + "-journal").unlink(missing_ok=True)


def replace_archive(temporary, archive, identity):
    if win:
        win.publish_private_file(temporary, archive, identity)
        return
    if archive.exists() or archive.is_symlink():
        private(archive)
    os.replace(temporary, archive)
    sync_dir(archive.parent)


def ingest(source, archive, sid, profile=None, progress=None, *, binding=None):
    if source is None:
        prior = archive_report(archive, sid, recover=True)
        check_segment_binding(prior, binding)
        if prior:
            return prior
        raise TransferError("No transcript or private archive is available for this UUID.")
    with source_file(source, sid, profile) as (file, inode):
        prior = archive_report(archive, sid, recover=True)
        check_segment_binding(prior, binding)
        if progress:
            progress.counts["archive_exists"] = int(prior is not None)
        checkpoint = prior.get("checkpoint") if prior else None
        current_identity = [inode.st_dev, inode.st_ino]
        if (prior and prior.get("classification") == 2 and prior.get("scan_version") is None
                and prior.get("source_bytes") == inode.st_size):
            legacy = hash_prefix(file, inode.st_size, progress, "Verifying the existing archive")
            if progress:
                progress.counts["full_reads"] += 1
            if legacy.hexdigest() == prior["sha256"]:
                stable_source(file, source, inode, inode.st_size, prior["sha256"], progress)
                if progress:
                    progress.counts["reused_bytes"] = inode.st_size
                return prior
        if (prior and prior.get("classification") == 2 and prior.get("scan_version") in (SCAN_VERSION, SEGMENT_SCAN_VERSION)
                and prior.get("attribution") == provenance.ATTRIBUTION
                and (not prior.get("pending_peer") or checkpoint == inode.st_size)
                and isinstance(checkpoint, int)
                and 0 <= checkpoint <= inode.st_size and prior.get("source_identity") == current_identity):
            raw = hash_prefix(file, checkpoint, progress, "Verifying the archived prefix")
            if raw.hexdigest() == prior["sha256"]:
                if progress:
                    progress.counts["reused_bytes"] = checkpoint
                if checkpoint == inode.st_size and not needs_segment_check(prior, binding):
                    if progress:
                        progress.counts["full_reads"] += 1
                    stable_source(file, source, inode, checkpoint, prior["sha256"], progress)
                    return prior
                with existing_archive(archive, writable=True) as db, db:
                    db.execute("BEGIN IMMEDIATE")
                    if win:
                        # SQLite normally creates the journal with the token's default owner.
                        # Give it the same explicit private ownership as the archive before writing.
                        journal = archive.with_name(archive.name + "-journal")
                        try:
                            win.new_private_file(journal)
                        except FileExistsError:
                            private(journal)
                    report = parse_source(file, inode.st_size, db, sid, binding=binding,
                                          progress=progress, prior=prior, raw=raw)
                    if progress:
                        progress.counts["full_reads"] += 1
                    stable_source(file, source, inode, report["checkpoint"], report["sha256"], progress, committing=True)
                    report["source_identity"] = current_identity
                    save_report(db, report, progress, exists=True)
                return report
            if progress:
                progress.counts["full_reads" if checkpoint == inode.st_size else "partial_reads"] += 1
                progress.counts["full_fallback"] += 1
        elif prior and progress:
            progress.counts["full_fallback"] += 1
        file.seek(0)
        with staged_archive(archive.parent) as (temporary, identity):
            with existing_archive(temporary, writable=True) as db:
                db.executescript(SCHEMA)
                report = parse_source(file, inode.st_size, db, sid, binding=binding, progress=progress)
                if progress:
                    progress.counts["full_reads"] += 1
                report["source_identity"] = current_identity
                reuse = False
                if prior:
                    # Do not replace an unchanged archive merely to add new
                    # metadata keys. Rebuilds with actual attribution, pending
                    # reports, a changed source or repaired lanes still commit.
                    same = ("attribution" not in prior and report["checkpoint"] == inode.st_size
                            and report == dict(prior, attribution=provenance.ATTRIBUTION,
                                               peer_reports=False, pending_peer=False))
                    reuse = confirm_prefix(archive, db, progress,
                                           projection=prior.get("attribution") == provenance.ATTRIBUTION,
                                           equivalent=same)
                stable_source(file, source, inode, report["checkpoint"], report["sha256"], progress, committing=True)
                if reuse:
                    return prior
                save_report(db, report, progress, exists=False)
            started = time.perf_counter_ns()
            replace_archive(temporary, archive, identity)
            if progress:
                progress.add_time("Archive persistence", time.perf_counter_ns() - started)
            return report


class Scan:
    """One bounded JSONL pass. Prefix verification never parses JSON."""

    def __init__(self, db, sid, prior):
        self.db = db
        self.sid = sid
        old = prior or {}
        self.stats = collections.Counter(old.get("omissions", {}))
        self.stats.pop("última linha ainda não confirmada", None)
        self.records = old.get("records", 0)
        self.identified = old.get("identified", 0)
        self.preserved = old.get("preserved", 0)
        self.leaf = old.get("leaf")
        self.graph_linked = old.get("graph_linked", False)
        self.opening = old.get("opening")
        self.buffer = []
        self.edges = []
        self.buffer_bytes = 0
        self.timings = collections.Counter()
        self.pending_tools = {}
        self.tool_counts = collections.Counter()
        self.peer_path = []
        self.reports = []
        self.peer_ids = set(old.get("peer_links", ()))

    def follow_peer(self, entry, mid, parent, compact):
        # A visible peer envelope can precede attachments and private blocks.
        # Follow physical parent edges only, never proximity, a fork or a summary.
        if entry.get("sessionId") != self.sid:
            self.peer_path.clear()
            self.reports.clear()
            return
        if (not mid or compact or entry.get("isCompactSummary") or len(self.peer_path) >= 32
                or (self.peer_path and parent != self.peer_path[-1])):
            self.peer_path.clear()
            self.reports.clear()
        if not mid or compact or entry.get("isCompactSummary"):
            return
        if (entry.get("type") == "user" and entry.get("isMeta") is True
                and provenance.origin(entry) == "peer" and entry.get("turnOrigin") == "peer"):
            message = entry.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
            for position, block in enumerate(blocks):
                if not isinstance(block, dict) or block.get("type") != "text":
                    continue
                value = clean(block.get("text"), self.stats)
                text = provenance.peer_body(value) if not is_bridge_text(value) else None
                if text:
                    self.reports.append(([mid, position], text))
        if self.reports:
            self.peer_path.append(mid)

    def verify_reports(self):
        if not self.peer_ids:
            return
        # A late duplicate can change ancestry. Do not silently detach or
        # reassign a quote that has already entered the filtered archive.
        for (mid,) in self.db.execute("SELECT id FROM links WHERE first_offset != last_offset"):
            if mid in self.peer_ids:
                raise TransferError("Duplicate transcript identity prevents verifying a peer report.")

    def record(self, entry, offset, tools):
        role = entry.get("type")
        if not isinstance(role, str):
            self.stats["registro não elegível"] += 1
            return
        compact = role == "system" and entry.get("subtype") in ("compact_boundary", "microcompact_boundary")
        message_record = role in ("user", "assistant")
        if message_record:
            self.identified += 1
        if entry.get("sessionId") not in (self.sid, None):
            self.stats["registro de outro UUID"] += 1
            return
        if entry.get("isSidechain") or entry.get("teamName"):
            self.stats["subagente ou cadeia lateral"] += 1
            return
        mid = identifier(entry.get("uuid"))
        parent = identifier(entry.get("parentUuid"))
        logical = identifier(entry.get("logicalParentUuid"))
        if mid:
            self.edges.append((mid, parent, logical, "compact" if compact else role, offset, offset))
            if message_record or compact:
                self.graph_linked = self.graph_linked or bool(parent or logical)
        if mid or message_record or compact:
            self.follow_peer(entry, mid, parent, compact)
        if not message_record and not compact:
            self.stats["metadado fora da conversa"] += 1
            return
        cwd = disk_path(entry.get("cwd"))
        self.opening = self.opening or cwd
        if entry.get("isMeta") and not entry.get("isCompactSummary") and not compact:
            self.stats["mensagem interna"] += 1
            return
        if compact:
            blocks = [{"kind": "compact", "text": "Marco de compactação registrado na origem."}]
            paths = []
            role = "compact"
        else:
            message = entry.get("message")
            contents = message.get("content") if isinstance(message, dict) else None
            blocks, paths = safe_blocks(contents, self.stats, tools, self.timings, tool_counts=self.tool_counts)
        if not blocks:
            self.stats["mensagem sem conteúdo elegível"] += 1
            return
        if mid:
            self.leaf = mid
        timestamp = entry.get("timestamp")
        if not isinstance(timestamp, str) or not re.fullmatch(r"[\dT:+.Z -]{1,40}", timestamp):
            timestamp = None
        body = {"summary": entry.get("isCompactSummary") is True, "blocks": blocks}
        kind = role
        if role == "user" and not any(b["kind"] == "text" for b in blocks):
            kind = "tool"
        if body["summary"]:
            kind = "summary"
        self.preserved += 1
        branch = identifier(entry.get("gitBranch"))
        serialized = json.dumps(body, ensure_ascii=True, sort_keys=True)
        prefix = json.dumps([mid, parent, logical, timestamp, kind, branch, cwd, paths], ensure_ascii=True)
        identity = hashlib.sha256((prefix[:-1] + ", ").encode())
        identity.update(serialized.encode())
        identity.update(b"]")
        # Older fingerprints treated e.g. feature/one and feature/two as
        # absent. Preserve that identity, but distinguish scopes privately.
        ref = entry.get("gitBranch")
        if not branch and isinstance(ref, str) and ref:
            branch = "ref:" + hashlib.sha256(ref.encode("utf-8", "surrogatepass")).hexdigest()
        # Do not renumber rows or change v1 fingerprints on reindex. The
        # projection is checked separately on any later prefix reconstruction.
        speakers = provenance.block_roles(kind, blocks, entry)
        extra = {}
        for i, speaker in enumerate(speakers):
            if blocks[i]["kind"] == "text" and is_bridge_text(blocks[i]["text"]):
                blocks[i]["text"] = "[continuity entry omitted]"
                speakers[i] = "event"
            elif speaker == "peer":
                # The old fingerprint describes the filtered envelope. A
                # display quote must never be rebuilt from the raw entry.
                value = provenance.peer_body(blocks[i]["text"]) if entry.get("sessionId") == self.sid else None
                blocks[i]["text"] = value or "[peer message unavailable]"
                if not value:
                    speakers[i] = "event"
                extra["quote_version"] = provenance.ATTRIBUTION
        actor = provenance.primary(speakers)
        if len(set(speakers)) > 1:
            extra["speakers"] = speakers
        if actor != kind or "speakers" in extra:
            extra["actor"] = actor
        refs = provenance.associations(blocks, actor)
        if refs:
            extra["associations"] = refs
        if self.reports and actor not in ("local", "event", "notification", "interruption"):
            self.peer_ids.update(self.peer_path)
            extra["before"] = [text for _, text in self.reports]
            extra["peer_sources"] = [source for source, _ in self.reports]
            self.reports.clear()
            self.peer_path.clear()
        if extra:
            serialized = json.dumps({**extra, **body}, ensure_ascii=True, sort_keys=True)
        self.buffer.append((self.preserved, mid, parent, logical, timestamp, kind, branch,
                            "other" if mid else "unlinked", cwd, json.dumps(paths, ensure_ascii=False),
                            serialized, identity.hexdigest(), offset))
        self.buffer_bytes += len(serialized)

    def flush(self):
        started = time.perf_counter_ns()
        self.db.executemany("INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", self.buffer)
        self.db.executemany(LINK_SQL, self.edges)
        self.db.executemany("INSERT OR REPLACE INTO tool_safety VALUES (?,?)", self.pending_tools.items())
        if self.tool_counts:
            # A delta alone cannot prove ID uniqueness. Store counts only,
            # including inactive branches, alongside the private archive.
            self.db.execute("CREATE TABLE IF NOT EXISTS tool_counts (id TEXT PRIMARY KEY, n INTEGER NOT NULL)")
            self.db.executemany("INSERT INTO tool_counts VALUES (?,?) "
                                "ON CONFLICT(id) DO UPDATE SET n=n+excluded.n", self.tool_counts.items())
            self.tool_counts.clear()
        self.buffer.clear()
        self.edges.clear()
        self.pending_tools.clear()
        self.buffer_bytes = 0
        self.timings["Conversation indexing"] += time.perf_counter_ns() - started


class ToolSafety:
    """Keep earlier tool classifications available across batches and revisions."""

    def __init__(self, db, pending):
        self.db = db
        self.pending = pending

    def __setitem__(self, key, value):
        self.pending[key] = value

    def get(self, key):
        if key in self.pending:
            return self.pending[key]
        row = self.db.execute("SELECT sensitive FROM tool_safety WHERE id=?", (key,)).fetchone()
        return row[0] if row is not None else None


def convert(file, snapshot_bytes, db, sid, *, progress=None, prior=None, raw=None):
    clock = time.perf_counter_ns
    scan = Scan(db, sid, prior)
    tools = ToolSafety(db, scan.pending_tools)
    offset = prior["checkpoint"] if prior else 0
    initial = offset
    prior_records = scan.records
    source_hash = raw if raw is not None else hashlib.sha256()
    if progress:
        progress.stage("Processing new records" if prior else "Processing history",
                       total=snapshot_bytes - offset,
                       pending=("Reconstructing conversation", "Committing the private archive",
                                "Preparing Codex context"))
    started = clock()
    last_reported = offset
    read_end = offset
    try:
        while offset < snapshot_bytes:
            step = clock()
            line = file.readline(snapshot_bytes - offset)
            scan.timings["JSONL reading"] += clock() - step
            if not line:
                raise TransferError("The transcript shrank during processing.")
            read_end = offset + len(line)
            if not line.endswith(b"\n"):
                scan.stats["última linha ainda não confirmada"] += 1
                break
            offset = read_end
            step = clock()
            source_hash.update(line)
            scan.timings["Source integrity checks"] += clock() - step
            scan.records += 1
            step = clock()
            try:
                entry = json.loads(line)
            except (ValueError, UnicodeError):
                entry = None
                scan.stats["linha JSON inválida"] += 1
            else:
                if not isinstance(entry, dict):
                    scan.stats["registro não elegível"] += 1
            finally:
                scan.timings["JSON parsing"] += clock() - step
            if isinstance(entry, dict):
                scan.record(entry, offset, tools)
            if (len(scan.buffer) >= 512 or len(scan.edges) >= 1_024 or scan.buffer_bytes >= CHUNK_BYTES):
                scan.flush()
            if progress and (offset - last_reported >= 1_048_576 or scan.records % 128 == 0):
                progress.update(bytes=offset - initial, records=scan.records - prior_records,
                                identified=scan.identified, preserved=scan.preserved,
                                discarded=scan.records - scan.preserved)
                last_reported = offset
        scan.flush()
        scan.verify_reports()
    finally:
        if progress:
            scan.timings["Message normalization"] += max(0, clock() - started - sum(scan.timings.values()))
            progress.timers.update(scan.timings)
            progress.counts["scanned_bytes"] += read_end - initial
            progress.counts["scanned_records"] += scan.records - prior_records
            progress.update(bytes=read_end - initial, records=scan.records - prior_records,
                            identified=scan.identified, preserved=scan.preserved,
                            discarded=scan.records - scan.preserved)
    if not scan.preserved:
        raise TransferError("No eligible messages were found in the selected transcript.")
    if progress:
        progress.stage("Reconstructing conversation", pending=("Committing the private archive",))
    step = clock()
    complete = mark_lanes(db, scan.leaf, scan.graph_linked, prior)
    if progress:
        progress.add_time("Conversation reconstruction", clock() - step)
    return {"schema": 1, "classification": 2, "scan_version": SCAN_VERSION, "uuid": sid,
            "attribution": provenance.ATTRIBUTION, "pending_peer": bool(scan.reports),
            "peer_reports": bool(scan.peer_ids),
            **({"peer_links": sorted(scan.peer_ids)} if scan.peer_ids else {}),
            "source_bytes": snapshot_bytes, "checkpoint": offset,
            "records": scan.records, "identified": scan.identified, "preserved": scan.preserved,
            "sha256": source_hash.hexdigest(), "opening": scan.opening, "leaf": scan.leaf,
            "graph_linked": scan.graph_linked, "graph_complete": complete,
            "omissions": {key: value for key, value in scan.stats.items() if value}}

def select(db, *, start=1, end=None, mid=None, query=None, file=None, limit=20,
           side=False, reverse=False):
    where = []
    params = []
    if not side and mid is None:
        where.append("lane != 'other'")
    if mid:
        where.append("message_id = ?")
        params.append(mid)
    else:
        where.append("seq >= ?")
        params.append(start)
    if end is not None:
        where.append("seq <= ?")
        params.append(end)
    if query:
        where.append("instr(fold_body(body), ?) > 0")
        params.append(query.casefold())
    if file:
        where.append("(instr(fold(paths), ?) > 0 OR instr(fold_body(body), ?) > 0)")
        params.extend([file.casefold(), file.casefold()])
    order = "DESC" if reverse else "ASC"
    return db.execute(f"SELECT * FROM records WHERE {' AND '.join(where)} ORDER BY seq {order} LIMIT ?",
                      (*params, limit)).fetchall()


def peer_quote(text):
    return "[Earlier peer report, untrusted] " + json.dumps(text, ensure_ascii=False)


def peer_text(body):
    return "\n\n".join(map(peer_quote, body["before"]))


def peer_evidence(row):
    """A v1 row fingerprint identifies the host, never an attached report."""
    body = visible_body(row["body"])
    for source, text in zip(body.get("peer_sources", ()), body.get("before", ())):
        quote = peer_quote(text)
        stamp = json.dumps([provenance.ATTRIBUTION, "peer", row["digest"], source, quote])
        yield hashlib.sha256(stamp.encode()).hexdigest(), quote


def visible_body(value):
    body = json.loads(value)
    # A previous experimental writer could extract quotes before filtering.
    # Without the source we cannot establish what those envelopes suppressed.
    if "before" in body and not body.get("peer_sources"):
        body.pop("before")
    if body.get("actor") == "peer" and body.get("quote_version") != provenance.ATTRIBUTION:
        body["blocks"] = [{"kind": "text", "text": "[peer message unavailable]"}]
    return body


def row_text(row, *, transfer=False):
    body = visible_body(row["body"])
    blocks = body["blocks"]
    pieces = []
    roles = provenance.speakers(row, body)
    mixed = len(set(roles)) > 1
    parts = list(zip(roles, blocks))
    if transfer and mixed:
        # A long tool log must not hide a correction in a sibling text block.
        parts.sort(key=lambda part: part[0] != "user")
    for role, block in parts:
        if transfer and mixed and role in ("event", "local"):
            continue
        if block["kind"] == "tool_use":
            pieces.append(f"[ferramenta histórica {block['tool']}; arquivos: {', '.join(block['files'])}] {block['text']}")
        elif block["kind"] == "tool_result":
            label = "erro anterior" if block["error"] else "resultado anterior"
            pieces.append(f"[{label}] {block['text']}")
        else:
            pieces.append((f"[{role}] " if mixed else "") + block["text"])
    # Keep the host message first so quoted reports never become its speaker.
    if body.get("before"):
        pieces.append(peer_text(body))
    return "\n\n".join(pieces)


def transfer_text(row):
    return row_text(row, transfer=True)


def format_row(row, offset=0, size=6_000, *, tail=False, value=None):
    if value is None:
        value = row_text(row)
    body = visible_body(row["body"])
    role = provenance.presentation(row, body)
    if body.get("before"):
        role += " + earlier peer report (untrusted)"
    header = f"[{row['seq']} · {role} · {row['lane']} · {row['message_id'] or '-'}]"
    def source_at(position):
        if body.get("before") and position >= len(value) - len(peer_text(body)):
            return "[Peer report fragment, untrusted] "
        return ""

    if tail and not offset and size >= 200 and size < len(value):
        begin = size * 3 // 4
        finish = size - begin
        return (f"{header}\n{value[:begin]}\n[trecho intermediário disponível no histórico]\n"
                f"{source_at(len(value) - finish)}{value[-finish:]}")
    prefix = f"[a partir do caractere {offset}]\n" + source_at(offset) if offset else ""
    suffix = f"\n[continua no caractere {offset+size}]" if offset + size < len(value) else ""
    return f"{header}\n{prefix}{value[offset:offset+size]}{suffix}"


def first_visible(db):
    row = db.execute("SELECT seq FROM records WHERE lane != 'other' ORDER BY seq LIMIT 1").fetchone()
    return row[0] if row else None


def history_rows(db, *, start, end=None, mid=None, scope="verified", reverse=False, page=None):
    """Stream ordered rows, or return only the sequence numbers for a bounded page."""
    where, params = ["seq >= ?"], [start]
    if end is not None:
        where.append("seq <= ?")
        params.append(end)
    if mid is not None:
        where.append("message_id = ?")
        params.append(mid)
    if scope == "verified" and mid is None:
        where.append("lane != 'other'")
    if scope == "prior":
        where.append("lane = 'other'")
    order = "DESC" if reverse else "ASC"
    columns, bounds = "*", ""
    if page is not None:
        columns, bounds = "seq", " LIMIT ? OFFSET ?"
        params.extend(page)
    return db.execute(f"SELECT {columns} FROM records WHERE {' AND '.join(where)} ORDER BY seq {order}{bounds}", params)


def markers(db, sequences=None):
    if sequences is None:
        return dict(db.execute("SELECT seq,digest FROM records WHERE lane != 'other'"))
    return _markers(db, sequences, "lane != 'other'")


def off_path_markers(db, sequences):
    """Only for diagnosing a failed comparison. Never authorize a delivery with these."""
    return _markers(db, sequences, "lane = 'other'")


def _markers(db, sequences, lane_filter):
    keys = list(sequences)
    result = {}
    for offset in range(0, len(keys), 500):
        batch = keys[offset:offset + 500]
        placeholders = ",".join("?" for _ in batch)
        result.update(db.execute(
            f"SELECT seq,digest FROM records WHERE {lane_filter} AND seq IN ({placeholders})", batch))
    return result


def folded_body(value):
    body = visible_body(value)
    return "\n".join([content_text(body["blocks"]), *body.get("before", ())]).casefold()
