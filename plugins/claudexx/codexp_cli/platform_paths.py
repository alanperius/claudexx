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


def windows_profile_identity(profile):
    from . import windows_files as win

    with win.pinned_directory(profile) as (handle, _):
        win.require_private(handle, owner_only=True)
        return win.directory_identity(handle)


def same_profile(first, second):
    if sys.platform == "win32":
        from . import windows_files as win

        with win.pinned_directory(first) as (left, _), win.pinned_directory(second) as (right, _):
            return win.directory_identity(left) == win.directory_identity(right)
    return first == second


def profile_state(root, profile, *, identity=None):
    if sys.platform == "win32":
        previous = hashlib.sha256(os.fsencode(os.path.normcase(profile))).hexdigest()[:32]
        try:
            (root / "profiles" / previous).lstat()
        except FileNotFoundError:
            pass
        else:
            raise ValueError("Experimental Windows profile state needs explicit recovery. Its files were preserved.")
        volume, index = identity if identity is not None else windows_profile_identity(profile)
        profile_key = f"windows:{volume:016x}:{index:032x}".encode("ascii")
    else:
        profile_key = os.fsencode(profile)
    key = hashlib.sha256(profile_key).hexdigest()[:32]
    return root / "profiles" / key


def powershell_word(value):
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError("The command contains a value that cannot be printed safely on one line.")
    escaped = re.sub(r"['‘’‚‛]", lambda match: match[0] * 2, value)
    return f"'{escaped}'"


def shell_command(arguments, *, state_home=None):
    if sys.platform != "win32":
        line = shlex.join(arguments)
        return f"CODEXP_HOME={shlex.quote(str(state_home))} {line}" if state_home else line
    words = [arg if re.fullmatch(r"[a-zA-Z0-9_./-]+", arg) else powershell_word(arg) for arg in arguments]
    line = ("& " if words[0].startswith("'") else "") + " ".join(words)
    if state_home:
        state = powershell_word(str(state_home))
        line = (f"& {{ $prior = $env:CODEXP_HOME; try {{ $env:CODEXP_HOME = {state}; {line} }} "
                "finally { $env:CODEXP_HOME = $prior } }")
    return line


def native_executable(name):
    if sys.platform != "win32":
        return shutil.which(name)
    if not name.lower().endswith(".exe"):
        name += ".exe"
    current = Path.cwd()
    for component in os.get_exec_path():
        directory = Path(component.strip('"'))
        if not directory.is_absolute() or directory == current:
            continue
        candidate = directory / name
        if candidate.is_file():
            target = candidate.resolve(strict=True)
            if target.suffix.lower() == ".exe":
                return str(candidate)
    return None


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
