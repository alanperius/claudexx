"""Read-only local reports. No transcript excerpts, identities or account information."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import sys

from . import continuity, history as h, platform_paths, transport, workspace


def trusted(path, directory=False):
    """Check physical files without reading a hook, manifest or credential."""
    info = path.lstat()
    return ((stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
            and not getattr(info, "st_file_attributes", 0) & 1024 and path.resolve(strict=True) == path)


def diagnosis(profile=None):
    rows = []

    def add(check, state, hint=""):
        rows.append({"check": check, "status": state, "hint": hint})

    add("Python 3.10+", "detected" if sys.version_info >= (3, 10) else "error",
        "Use Python 3.10 or newer." if sys.version_info < (3, 10) else "")
    for agent in ("claude", "codex"):
        present = shutil.which(agent) is not None
        add(agent + " executable", "detected" if present else "unavailable",
            "" if present else "Check PATH in your terminal. Interactive aliases cannot be checked here.")
    add("CLI versions and alias resolution", "unknown", "Check --version in the two original tabs.")
    package = Path(__file__).parent
    if not trusted(package / "VERSION") or (package / "VERSION").stat().st_size > 64:
        raise ValueError("Check your Claudexx package.")
    version = (package / "VERSION").read_text(encoding="ascii").strip()
    if not version or not all(c in "0123456789.-abetrclph" for c in version) or len(version) > 40:
        raise ValueError("Invalid local package version.")
    roots = {"Claude": profile or os.environ.get("CLAUDE_CONFIG_DIR"),
             "Codex": os.environ.get("CODEX_HOME") or Path.home() / ".codex"}
    for agent, root in roots.items():
        try:
            if not root:
                raise ValueError
            directory = h.require_profile(root)
            if not trusted(directory, True):
                raise ValueError
            add(agent + " profile directory", "detected")
        except (ValueError, RuntimeError, OSError, h.TransferError):
            add(agent + " profile directory", "error", "Select the original isolated profile and check directory access.")
            continue
        catalog = "claudexx-marketplace" if agent == "Claude" else "claudexx-local"
        cache = directory / "plugins/cache" / catalog / "claudexx"
        try:
            if not trusted(cache, True):
                raise ValueError
            release = cache / version
            hook = "hooks/register.js" if agent == "Claude" else "hooks/codex-return.py"
            native = ".claude-plugin/plugin.json" if agent == "Claude" else ".codex-plugin/plugin.json"
            if not trusted(release, True) or not trusted(release / native):
                raise ValueError
            add(agent + " cache at " + version, "detected")
            if not trusted(release / hook):
                raise ValueError
            add(agent + " hook file", "detected")
        except (ValueError, RuntimeError, OSError):
            add(agent + " package or hook", "warning", "Check the active plugin version and reinstall missing files.")
        if agent == "Codex":
            try:
                found = transport.daemon_socket(directory)
                add("Native endpoint metadata", "detected" if found else "unknown",
                    "Liveness and server version were not probed." if found else
                    "Automatic startup can be normal. Try the copied resume command.")
            except (OSError, ValueError, h.TransferError):
                add("Native endpoint metadata", "error", "Check CODEX_HOME and endpoint ownership before retrying.")
    add("Hook trust and activation", "unknown", "Review /hooks in Codex and both plugin lists.")
    try:
        storage = platform_paths.private_state()
        h.private(storage, directory=True)
        if not os.access(storage, os.R_OK | os.W_OK):
            raise PermissionError
        add("Private storage permissions", "detected")
    except FileNotFoundError:
        add("Private storage", "unknown", "Storage is created on first transfer.")
    except (ValueError, OSError, h.TransferError):
        add("Private storage", "error", "Check ownership, private permissions and native filesystem support.")
    available = sys.platform == "win32" or any(shutil.which(x) for x in ("pbcopy", "xclip", "wl-copy"))
    add("Clipboard", "unknown" if available else "unavailable",
        "Clipboard access was not attempted. Copy the printed command if necessary.")
    return {"schema": 1, "version": version, "checks": rows}


def doctor(profile=None, *, as_json=False):
    data = diagnosis(profile)
    if as_json:
        return json.dumps(data, ensure_ascii=True)
    return "\n".join(["Claudexx Doctor — " + data["version"]] + [
        f"{row['check']} — {row['status']} {row['hint']}".rstrip() for row in data["checks"]])


@contextlib.contextmanager
def snapshot(source, sid, root, binding=None):
    """Read an unchanged archive or use temporary memory. No staging files or locks."""
    with h.source_file(source, sid, h.PROFILE) as (file, inode):
        if inode.st_size <= 32 * 1024 * 1024:
            with contextlib.closing(sqlite3.connect(":memory:")) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA temp_store=MEMORY")
                db.executescript(h.SCHEMA)
                report = h.parse_source(file, inode.st_size, db, sid, binding=binding)
                h.stable_source(file, source, inode, report["checkpoint"], report["sha256"], None)
                yield db, report
            return
        if root is not None:
            archive = root / "history.sqlite3"
            if archive.exists():
                with h.read_archive(archive) as db:
                    report = h.metadata(db)
                    if report["uuid"] == sid and report.get("checkpoint") == inode.st_size:
                        h.stable_source(file, source, inode, inode.st_size, report["sha256"], None, committing=True)
                        yield db, report
                        return
        raise h.TransferError("A fresh preview over 32 MiB requires an unchanged private archive. No transfer was made.")


def forward(args):
    from . import codexp as c
    sid = args.from_claude
    location = h.ROOT / "sessions" / sid
    root, state = None, {}
    if location.exists() or location.is_symlink():
        h.private(h.ROOT.parent, directory=True)
        h.private(h.ROOT, directory=True)
        root = c.binding_directory(sid)
        state = c.load_binding(root / "binding.json", sid, None)
    c.linked_codex_home(state, requested=args.codex_home, default=args.default_codex_home)
    with snapshot(args.transcript_path, sid, root, state) as (db, report):
        c.verify_delivered(db, state, report)
        statuses = {}
        primary, projects = c.worktrees(db, report, statuses=statuses)
        risk = ""
        if primary:
            workspace.guard(state, primary)
            old = state.get("workspace_v1")
            edits = workspace.operation_paths(primary, db, state.get("last_seq", 0))
            changes = workspace.shared_paths(state)
            current = workspace.capture(primary, projects[0] if projects else {}, statuses.get(str(primary)),
                                        old, edits.union(changes))
            risk = workspace.notice(workspace.compare(old, current, claude=edits, codex=changes))
        after = state.get("last_seq", 0)
        seen = set(state.get("injected", [])) | {int(v) for v in state.get("uncertain_markers", {})}
        repair = bool(state.get("revision") and c.needs_upgrade(state))
        window = c.selection.Window(report, state.get("delivered"), binding=state, options=args)
        if after and not repair:
            window.admin = bool(state.get("admin_context"))
            window.resume(state.get("open_prompt"), state.get("delivered", {}))
        # Use the offline fallback, never ask the provider or create a destination.
        text, selected, _ = c.sample(db, c.context_budget(args.mode, {})[0] - 2000, seen, after=0 if repair else after, window=window,
                                     repair=after if repair else 0,
                                     fingerprints=(*state.get("delivered", {}).values(),
                                                   *state.get("uncertain_markers", {}).values()))
        count, = db.execute("SELECT COUNT(*) FROM records WHERE lane!='other' AND seq>?", (after,)).fetchone()
        index = continuity.from_archive(db, selected, through=report["preserved"]).packet()["refs"]
        return "\n".join(filter(None, [
            "Claudexx — Transfer preview", "Claude Code → Codex · " + args.mode,
            "Existing link" if state.get("thread_id") else "New link",
            f"History analyzed: {report['checkpoint']} bytes · New visible rows: {count}",
            f"Offline sample: {len(selected)} excerpts (~{(len(text.encode()) + 2) // 3} estimated tokens)",
            f"Explicit choices in sample: {len(index.get('confirmed', []))}",
            "Actual selection depends on the native window and instruction size.", risk,
            "No context transferred."]))


def reverse(sid, thread=None, *, hook_turn=None, expected_home=None, deadline=None):
    from . import codexp as c
    directory = c.binding_directory(sid)
    path = directory / "binding.json"
    state = c.load_binding(path, sid, thread)
    target = c.linked_codex_home(state)
    if expected_home is not None and target != expected_home:
        raise h.TransferError("The link is in a different Codex home.")
    current = h.session_id(state.get("thread_id"))
    executable = c.codex_executable(state.get("codex_command"))
    with c.AppServer(executable, c.actual_dir(state.get("cwd")) or directory,
                     {**os.environ, "CODEX_HOME": str(target)}, deadline=deadline,
                     use_daemon=bool(hook_turn or state.get("native_reference"))) as server:
        evidence, _ = c.bridge.collect(server, current, state.get("return_checkpoint", {}),
                                       omit_turn=hook_turn, codex_home=target)
    value = c.bridge.pending_packet(directory, state) if state.get("return_pending") else None
    pending = value["records"] if value else []
    if pending and evidence and evidence[:len(pending)] != pending:
        raise h.TransferError("The pending return and live evidence diverged. No transfer was made.")
    if state != c.load_binding(path, sid, current):
        raise h.TransferError("The pending return changed. Preview again.")
    skipped = c.bridge.attempted_prefix(directory, state, value) if value else 0
    return ("Claudexx — Transfer preview\nCodex → Claude Code · Existing link\n"
            f"Pending records: {len(pending)} · Already offered: {skipped}\n"
            f"New records beyond pending: {max(0, len(evidence) - len(pending))}\n"
            "No context transferred.")
