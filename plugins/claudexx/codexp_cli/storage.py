"""Inspect private session data and remove only confirmed orphaned archives."""

import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
import re
import stat
import time
from typing import NamedTuple
import uuid

from . import history as h, platform_paths

if os.name == "posix":
    import fcntl


class FileSnapshot(NamedTuple):
    device: int
    inode: int
    size: int
    mtime_ns: int
    ctime_ns: int
    private_file: bool


def snapshot(info):
    regular = stat.S_ISREG(info.st_mode)
    private = regular and info.st_nlink == 1 and info.st_uid == h.user_id() and not info.st_mode & 0o077
    return FileSnapshot(info.st_dev, info.st_ino, info.st_size if regular else 0,
                        info.st_mtime_ns, info.st_ctime_ns, private)


@contextmanager
def open_directory(path):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(path.anchor, flags)
    try:
        for component in path.parts[1:]:
            next_descriptor = os.open(component, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = next_descriptor
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def file_lock(directory, name, mode):
    flags = os.O_NOFOLLOW | os.O_NONBLOCK
    shared = mode == fcntl.LOCK_SH
    if shared:
        # A resumed client can have read access but no write access outside
        # its project. Opening even an existing lock with O_CREAT may fail.
        try:
            descriptor = os.open(name, flags | os.O_RDONLY, dir_fd=directory)
        except FileNotFoundError:
            descriptor = os.open(name, flags | os.O_RDONLY | os.O_CREAT, 0o600, dir_fd=directory)
    else:
        descriptor = os.open(name, flags | os.O_RDWR | os.O_CREAT, 0o600, dir_fd=directory)
    with os.fdopen(descriptor, "r" if shared else "r+") as lock:
        if not snapshot(os.fstat(lock.fileno())).private_file:
            raise h.TransferError("The session lock is not a private, unshared file.")
        try:
            fcntl.flock(lock, mode | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise h.TransferError("This transfer or its archive is still in use.") from exc
        yield


@contextmanager
def protected_directory(path):
    with open_directory(path) as directory:
        info = os.fstat(directory)
        if info.st_uid != h.user_id() or info.st_mode & 0o077:
            raise h.TransferError("The session directory is not private.")
        yield directory


@contextmanager
def archive_reader(path):
    if h.win:
        try:
            with h.win.locked_file(path / "archive-access.lock", shared=True):
                yield
        except BlockingIOError as exc:
            raise h.TransferError("This transfer or its archive is still in use.") from exc
        return
    with protected_directory(path) as directory, file_lock(directory, "archive-access.lock", fcntl.LOCK_SH):
        yield


@contextmanager
def locked_directory(path):
    with (protected_directory(path) as directory, file_lock(directory, "lock", fcntl.LOCK_EX),
          file_lock(directory, "archive-access.lock", fcntl.LOCK_EX)):
        yield directory

def directories():
    parent = platform_paths.authorized_path(h.ROOT / "sessions")
    try:
        h.private(h.ROOT, directory=True)
        h.private(parent, directory=True)
    except FileNotFoundError:
        return
    for directory in sorted(parent.iterdir()):
        try:
            h.session_id(directory.name)
        except h.TransferError:
            continue
        yield h.private(directory, directory=True)


def inspect(directory):
    if h.win:
        return inspect_windows(directory)
    with protected_directory(directory) as descriptor:
        return inspect_open(directory.name, descriptor)


def owned_windows_snapshot(handle, identity):
    info = h.win.file_information(handle)
    basic = h.win.basic_information(handle)
    epoch = 116_444_736_000_000_000
    return FileSnapshot(identity.volume, identity.index, info.size_high << 32 | info.size_low,
                        (basic.write - epoch) * 100, (basic.change - epoch) * 100, True)


def windows_snapshot(path):
    with h.win.opened(path) as (handle, identity):
        h.win.require_private(handle)
        return owned_windows_snapshot(handle, identity)


def inspect_windows(directory):
    files = {}
    bound = {}
    with h.win.private_root(directory):
        for path in directory.iterdir():
            if path.name in {"lock", "archive-access.lock"}:
                continue
            try:
                files[path.name] = windows_snapshot(path)
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                # Unexpected entries prevent orphan cleanup and are never opened as JSON.
                files[path.name] = FileSnapshot(0, 0, 0, 0, 0, False)
        if "binding.json" in files:
            with h.win.opened(directory / "binding.json") as (handle, identity):
                h.win.require_private(handle)
                if owned_windows_snapshot(handle, identity) != files["binding.json"]:
                    raise h.TransferError("The binding changed during inspection.")
                with h.win.binary_stream(handle) as stream:
                    bound = json.load(stream)
    return summarize(directory.name, files, bound)


def inspect_open(sid, descriptor):
    files = {}
    for name in os.listdir(descriptor):
        if name not in {"lock", "archive-access.lock"}:
            try:
                files[name] = snapshot(os.stat(name, dir_fd=descriptor, follow_symlinks=False))
            except FileNotFoundError:
                continue
    bound = {}
    if "binding.json" in files:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        if not files["binding.json"].private_file:
            raise h.TransferError("The binding is not a private, unshared file.")
        with os.fdopen(os.open("binding.json", flags, dir_fd=descriptor), "rb") as stream:
            if snapshot(os.fstat(stream.fileno())) != files["binding.json"]:
                raise h.TransferError("The binding changed during inspection.")
            bound = json.load(stream)
    return summarize(sid, files, bound)


def summarize(sid, files, bound):
    if "binding.json" in files and (not isinstance(bound, dict) or bound.get("uuid") != sid
            or bound.get("profile_id", h.ROOT.name) != h.ROOT.name
            or bound.get("origin_profile", str(h.PROFILE)) != str(h.PROFILE)):
        raise h.TransferError("A session binding does not match the selected profile.")
    pending = [field for field in ("return_pending", "pending_injection") if bound.get(field)]
    last = max((info.mtime_ns for info in files.values()), default=0) / 1_000_000_000
    return {"session": sid, "linked": bool(bound.get("thread_id")), "pending": pending,
            "bytes": sum(info.size for info in files.values()), "last_modified": last or None}, files

def recoverable_archives():
    root = platform_paths.authorized_path(h.ROOT)
    try:
        h.private(root, directory=True)
    except FileNotFoundError:
        return
    for folder in sorted(root.iterdir()):
        if not re.fullmatch(r"\.cleanup-[a-f0-9]{32}", folder.name):
            continue
        if h.win:
            with h.win.private_root(folder):
                for path in sorted(folder.iterdir()):
                    h.session_id(path.name)
                    try:
                        archive = windows_snapshot(path)
                    except (OSError, ValueError):
                        yield path, 0, "unverified file"
                    else:
                        yield path, archive.size, "retained"
            continue
        with protected_directory(folder) as descriptor:
            for name in sorted(os.listdir(descriptor)):
                h.session_id(name)
                try:
                    info = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                archive = snapshot(info)
                status = "retained" if archive.private_file else "unverified file"
                if info.st_nlink > 1 and stat.S_ISREG(info.st_mode) and info.st_uid == h.user_id():
                    try:
                        with protected_directory(root / "sessions" / name) as session:
                            active = snapshot(os.stat("history.sqlite3", dir_fd=session, follow_symlinks=False))
                        if (archive.device, archive.inode) == (active.device, active.inode):
                            status = "restored, extra link retained"
                    except (OSError, h.TransferError):
                        pass
                yield folder / name, archive.size, status


def list_storage(details=False):
    observations = (inspect(directory) for directory in directories())
    rows = [summary for summary, files in observations if files]
    print(f"{len(rows)} sessions, {sum(row['bytes'] for row in rows):,} bytes, "
          f"{sum(row['linked'] for row in rows)} links. Automatic cleanup is off.")
    recoverable = list(recoverable_archives())
    if recoverable:
        print(f"{len(recoverable)} recovery archives remain after interruption. Use storage --details for locations.")
    if details:
        for path, size, status in recoverable:
            print(f"Recovery archive  {size:,} bytes  {status}  {path}")
        for row in rows:
            stamp = (datetime.fromtimestamp(row["last_modified"], timezone.utc).isoformat(timespec="seconds")
                     if row["last_modified"] is not None else "unknown")
            pending = ", ".join(row["pending"]) or "none"
            print(f"{row['session']}  {row['bytes']:,} bytes  last state change {stamp}  "
                  f"linked {row['linked']}  pending {pending}")
    return 0


def verify_path(path, descriptor):
    platform_paths.authorized_path(path)
    anchored = os.fstat(descriptor)
    current = path.lstat()
    if (anchored.st_dev, anchored.st_ino) != (current.st_dev, current.st_ino):
        raise h.TransferError("A directory changed during cleanup.")


def orphan_files(files):
    return files.keys() == {"history.sqlite3"} and files["history.sqlite3"].private_file


def directory_stamp(info):
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns


def verify_source_snapshot(projects, descriptor, identity, children):
    verify_path(projects, descriptor)
    if directory_stamp(os.fstat(descriptor)) != identity:
        raise h.TransferError("The source projects directory changed.")
    for name, previous in children.items():
        current = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
        if directory_stamp(current) != previous:
            raise h.TransferError("A source project directory changed.")
    verify_path(projects, descriptor)
    if directory_stamp(os.fstat(descriptor)) != identity:
        raise h.TransferError("The source projects directory changed.")


def source_snapshot(projects, descriptor, sid):
    verify_path(projects, descriptor)
    identity = directory_stamp(os.fstat(descriptor))
    children = {}
    for name in os.listdir(descriptor):
        info = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
        if not stat.S_ISDIR(info.st_mode):
            continue
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        child = os.open(name, flags, dir_fd=descriptor)
        try:
            expected = directory_stamp(os.fstat(child))
            if directory_stamp(info) != expected:
                raise h.TransferError("A source project directory changed.")
            try:
                os.stat(f"{sid}.jsonl", dir_fd=child, follow_symlinks=False)
            except FileNotFoundError:
                children[name] = expected
            else:
                return None
        finally:
            os.close(child)
    verify_source_snapshot(projects, descriptor, identity, children)
    return identity, children

def is_orphan(sid, files):
    if not orphan_files(files):
        return False
    projects = h.profile_projects()
    if h.win:
        return h.find_source(sid) is None
    with open_directory(projects) as descriptor:
        return source_snapshot(projects, descriptor, sid) is not None

def plan(session, cutoff):
    selected, protected = [], []
    for directory in directories():
        if session is not None and directory.name != session:
            continue
        summary, files = inspect(directory)
        if cutoff is not None and (summary["last_modified"] is None or summary["last_modified"] >= cutoff):
            continue
        if not files:
            continue
        if is_orphan(directory.name, files):
            selected.append((directory, files["history.sqlite3"]))
        else:
            protected.append(directory.name)
    return selected, protected

def archive_fingerprint(descriptor, name, expected):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    digest = hashlib.sha256()
    with os.fdopen(os.open(name, flags, dir_fd=descriptor), "rb") as stream:
        if snapshot(os.fstat(stream.fileno())) != expected or not expected.private_file:
            raise h.TransferError("The archive changed.")
        remaining = expected.size
        while remaining:
            chunk = stream.read(min(remaining, 1024 * 1024))
            if not chunk:
                raise h.TransferError("The archive changed while reading it.")
            digest.update(chunk)
            remaining -= len(chunk)
        if stream.read(1) or snapshot(os.fstat(stream.fileno())) != expected:
            raise h.TransferError("The archive changed while reading it.")
    return digest.hexdigest()


def fingerprints(selected):
    digests = []
    for directory, info in selected:
        with protected_directory(directory) as descriptor:
            digests.append(archive_fingerprint(descriptor, "history.sqlite3", info))
    return digests


def token(selected, digests):
    scope = [str(h.ROOT), [(directory.name, info, digest)
                           for (directory, info), digest in zip(selected, digests, strict=True)]]
    return hashlib.sha256(json.dumps(scope).encode()).hexdigest()[:16]


@contextmanager
def quarantine():
    with protected_directory(h.ROOT) as root:
        name = f".cleanup-{uuid.uuid4().hex}"
        os.mkdir(name, 0o700, dir_fd=root)
        vault = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
        try:
            yield name, vault
        finally:
            empty = not os.listdir(vault)
            os.close(vault)
            if empty:
                os.rmdir(name, dir_fd=root)


def remove_archive(directory, expected, digest, descriptor, vault, vault_fd):
    name = "history.sqlite3"
    _, files = inspect_open(directory.name, descriptor)
    if not orphan_files(files) or files[name] != expected:
        raise h.TransferError("The archive changed.")
    projects = h.profile_projects()
    with open_directory(projects) as source:
        evidence = source_snapshot(projects, source, directory.name)
        if evidence is None:
            raise h.TransferError("The original transcript is available.")
        verify_path(directory, descriptor)
        if snapshot(os.stat(name, dir_fd=descriptor, follow_symlinks=False)) != expected:
            raise h.TransferError("The archive changed.")
        quarantine_name = directory.name
        os.rename(name, quarantine_name, src_dir_fd=descriptor, dst_dir_fd=vault_fd)
        try:
            moved = snapshot(os.stat(quarantine_name, dir_fd=vault_fd, follow_symlinks=False))
            if not moved.private_file or moved[:4] != expected[:4]:
                raise h.TransferError("The archive changed during removal.")
            if archive_fingerprint(vault_fd, quarantine_name, moved) != digest:
                raise h.TransferError("The archive contents changed during removal.")
            if source_snapshot(projects, source, directory.name) != evidence:
                raise h.TransferError("The source projects changed during removal.")
            verify_path(directory, descriptor)
            if set(os.listdir(descriptor)) - {"lock", "archive-access.lock"}:
                raise h.TransferError("Unexpected session data appeared during removal.")
            if snapshot(os.stat(quarantine_name, dir_fd=vault_fd, follow_symlinks=False)) != moved:
                raise h.TransferError("The archive changed during removal.")
            os.unlink(quarantine_name, dir_fd=vault_fd)
        except (OSError, ValueError, h.TransferError, KeyboardInterrupt):
            try:
                os.link(quarantine_name, name, src_dir_fd=vault_fd, dst_dir_fd=descriptor, follow_symlinks=False)
            except OSError as exc:
                raise h.TransferError(f"Unable to restore the archive. Check private recovery: {vault}/{quarantine_name}.") from exc
            try:
                os.unlink(quarantine_name, dir_fd=vault_fd)
            except OSError as exc:
                raise h.TransferError(f"The archive was restored. An extra link remains at {vault}/{quarantine_name}.") from exc
            raise



def cleanup(argv):
    parser = argparse.ArgumentParser(prog="codexp cleanup", description=__doc__)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--session", metavar="UUID")
    scope.add_argument("--older-than", metavar="90d")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--preview", action="store_true")
    action.add_argument("--confirm", metavar="PREVIEW-TOKEN")
    args = parser.parse_args(argv)
    if h.win and args.confirm is not None:
        raise h.TransferError("Archive cleanup is preview-only on Windows. Use storage --details to inspect saved state.")
    session = h.session_id(args.session) if args.session is not None else None
    cutoff = None
    if args.older_than is not None:
        if not re.fullmatch(r"[1-9][0-9]{0,3}d", args.older_than):
            parser.error("--older-than expects a day count such as 90d")
        cutoff = time.time() - int(args.older_than[:-1]) * 86400
    selected, protected = plan(session, cutoff)
    if args.preview:
        for directory, info in selected:
            print(f"{directory.name}  filtered SQLite archive  {info.size:,} bytes")
        for sid in protected:
            print(f"{sid}  protected (source exists or other session state is present)")
        if not selected:
            print("No orphaned archives are eligible for removal.")
        elif h.win:
            print("Archive cleanup is preview-only on Windows. The listed archives were preserved.")
        else:
            print(f"Confirmation token: {token(selected, fingerprints(selected))}")
        return 0
    digests = fingerprints(selected)
    if not selected or args.confirm != token(selected, digests):
        raise h.TransferError("The selection or archive changed. Run cleanup with --preview again.")
    removed = 0
    with ExitStack() as locks:
        descriptors = [locks.enter_context(locked_directory(directory)) for directory, _ in selected]
        if plan(session, cutoff)[0] != selected:
            raise h.TransferError("The selection changed while acquiring locks. Nothing was removed.")
        try:
            with quarantine() as (vault, vault_fd):
                for (directory, expected), digest, descriptor in zip(selected, digests, descriptors, strict=True):
                    remove_archive(directory, expected, digest, descriptor, vault, vault_fd)
                    removed += 1
                    os.fsync(descriptor)
                    print(f"Removed the filtered archive for {directory.name}.")
        except (OSError, ValueError, h.TransferError) as exc:
            detail = f" {exc}" if isinstance(exc, h.TransferError) else ""
            raise h.TransferError(f"Cleanup stopped after removing {removed} of {len(selected)} archives."
                                  f"{detail} Review the remaining archives with a new preview.") from exc
    return 0
