"""Platform paths and explicit profile boundaries."""

import hashlib
import os
from pathlib import Path
import shutil
import stat
import sys


def user_id():
    if not hasattr(os, "getuid"):
        raise ValueError("This platform does not yet support codexp private ownership checks.")
    return os.getuid()


def try_exclusive_lock(descriptor):
    # Load the POSIX backend only when reserving a transfer.
    import fcntl

    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)


def peak_process_rss():
    try:
        import resource

        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    except (ImportError, OSError, ValueError):
        return None
    return int(value) if sys.platform == "darwin" else int(value) * 1024


def default_state():
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "codexp"
    return Path(os.environ.get("XDG_STATE_HOME") or home / ".local" / "state") / "codexp"


def protected_claude_paths():
    return (Path.home() / ".claude", Path.home() / ".claude.json")


def authorized_path(value, *, home_allowed=False):
    path = Path(value).expanduser().absolute()
    if ".." in path.parts or any(path.is_relative_to(blocked) for blocked in protected_claude_paths()):
        raise ValueError("Path is outside the authorized boundary.")
    if path == Path.home() and not home_allowed:
        raise ValueError("Use an explicit physical path without symbolic links.")
    for component in (*reversed(path.parents), path):
        try:
            if stat.S_ISLNK(component.lstat().st_mode):
                raise ValueError("Use an explicit physical path without symbolic links.")
        except FileNotFoundError:
            break
    return path


def private_state():
    return authorized_path(os.environ.get("CODEXP_HOME") or default_state())


def profile_state(root, profile):
    key = hashlib.sha256(os.fsencode(profile)).hexdigest()[:32]
    return root / "profiles" / key


def clipboard_command():
    return shutil.which("pbcopy") if sys.platform == "darwin" else None


def clipboard_read_command():
    reader = shutil.which("pbpaste") if sys.platform == "darwin" else None
    return [reader, "-Prefer", "txt"] if reader else None
