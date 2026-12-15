"""Platform paths and explicit profile boundaries."""

import hashlib
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import sys
import time


def user_id():
    if not hasattr(os, "getuid"):
        raise ValueError("This platform does not yet support codexp private ownership checks.")
    return os.getuid()


def try_exclusive_lock(descriptor):
    # Load the POSIX backend only when reserving a transfer.
    import fcntl

    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)


def acquire_lock(try_lock, *, wait, on_wait=None):
    deadline = time.monotonic() + wait
    waiting = False
    while True:
        try:
            try_lock()
            return
        except BlockingIOError:
            if not waiting and on_wait:
                on_wait()
                waiting = True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            time.sleep(min(0.10, remaining))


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
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        return (local if local.is_absolute() else home / "AppData" / "Local") / "codexp"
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
    if sys.platform == "win32":
        from .windows_files import local_ntfs

        path = local_ntfs(path)
    for component in (*reversed(path.parents), path):
        try:
            info = component.lstat()
            if stat.S_ISLNK(info.st_mode) or (getattr(info, "st_file_attributes", 0) & 0x400):
                raise ValueError("Use an explicit physical path without symbolic links.")
        except FileNotFoundError:
            break
    if sys.platform == "win32":
        physical = path.resolve()
        if physical != path:
            raise ValueError("Use the physical Windows path without redirects or short names.")
        return physical
    return path


def private_state():
    return authorized_path(os.environ.get("CODEXP_HOME") or default_state())


def profile_state(root, profile):
    profile_key = os.path.normcase(profile) if sys.platform == "win32" else profile
    key = hashlib.sha256(os.fsencode(profile_key)).hexdigest()[:32]
    return root / "profiles" / key


def shell_command(arguments):
    if sys.platform != "win32":
        return shlex.join(arguments)
    if any(any(ord(character) < 32 or ord(character) == 127 for character in arg) for arg in arguments):
        raise ValueError("The command contains a value that cannot be printed safely on one line.")
    words = [arg if re.fullmatch(r"[a-zA-Z0-9_./-]+", arg)
             else "'" + re.sub(r"['‘’‚‛]", lambda match: match[0] * 2, arg) + "'"
             for arg in arguments]
    return ("& " if words[0].startswith("'") else "") + " ".join(words)


def launcher_command(launcher):
    executable = str(launcher or "codexp")
    if sys.platform == "win32" and executable.lower().endswith(".py"):
        return [sys.executable, "-I", "-B", executable]
    return [executable]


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
