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
    state_home = Path(os.environ.get("XDG_STATE_HOME", ""))
    if not state_home.is_absolute():
        state_home = home / ".local" / "state"
    return state_home / "codexp"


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


def _clipboard_argv(executable, *args):
    path = shutil.which(executable)
    return (path, *args) if path else None


def clipboard_commands():
    """Choose one clipboard and return its writer and readback commands."""
    if sys.platform == "darwin":
        return _clipboard_argv("pbcopy"), _clipboard_argv("pbpaste", "-Prefer", "txt")
    if sys.platform.startswith("linux"):
        if os.environ.get("WAYLAND_DISPLAY"):
            writer = _clipboard_argv("wl-copy", "--type", "text/plain;charset=utf-8")
            reader = _clipboard_argv("wl-paste", "--no-newline", "--type", "text")
            if writer and reader:
                return writer, reader
        if os.environ.get("DISPLAY"):
            for name, write_option, read_option in (
                ("xclip", "-in", "-out"), ("xsel", "--input", "--output"),
            ):
                selection = ("-selection", "clipboard") if name == "xclip" else ("--clipboard",)
                writer = _clipboard_argv(name, *selection, write_option)
                if writer:
                    return writer, (writer[0], *selection, read_option)
    return None, None
