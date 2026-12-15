"""Run a credential-free Windows fixture as a restricted copy of the runner user."""

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import os
import subprocess
import sys
from pathlib import Path
import tempfile

from codexp_cli import windows_files as win, windows_peer as peer

TOKEN_ASSIGN_PRIMARY = 1
TOKEN_DUPLICATE = 2
LUA_TOKEN = 4
CREATE_NO_WINDOW = 0x08000000
CREATE_UNICODE_ENVIRONMENT = 0x00000400
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 258


class StartupInfo(ctypes.Structure):
    _fields_ = [("size", win.DWORD), ("reserved", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR),
                ("title", wintypes.LPWSTR), ("x", win.DWORD), ("y", win.DWORD), ("width", win.DWORD),
                ("height", win.DWORD), ("columns", win.DWORD), ("rows", win.DWORD), ("fill", win.DWORD),
                ("flags", win.DWORD), ("show", wintypes.WORD), ("reserved_size", wintypes.WORD),
                ("reserved_data", win.PTR), ("stdin", win.HANDLE), ("stdout", win.HANDLE),
                ("stderr", win.HANDLE)]


class ProcessInfo(ctypes.Structure):
    _fields_ = [("process", win.HANDLE), ("thread", win.HANDLE), ("pid", win.DWORD), ("tid", win.DWORD)]


restrict = win.api(win.security, "CreateRestrictedToken", win.BOOL, win.HANDLE, win.DWORD,
                   win.DWORD, win.PTR, win.DWORD, win.PTR, win.DWORD, win.PTR, ctypes.POINTER(win.HANDLE))
create = win.api(win.security, "CreateProcessAsUserW", win.BOOL, win.HANDLE, win.WIDE, wintypes.LPWSTR,
                 win.PTR, win.PTR, win.BOOL, win.DWORD, win.PTR, win.WIDE,
                 ctypes.POINTER(StartupInfo), ctypes.POINTER(ProcessInfo))
wait = win.api(win.kernel, "WaitForSingleObject", win.DWORD, win.HANDLE, win.DWORD)
terminate = win.api(win.kernel, "TerminateProcess", win.BOOL, win.HANDLE, wintypes.UINT)


@contextmanager
def standard_token():
    raw, limited = win.HANDLE(), win.HANDLE()
    access = win.TOKEN_QUERY | TOKEN_DUPLICATE | TOKEN_ASSIGN_PRIMARY
    win.require_ok(win.open_token(win.current_process(), access, ctypes.byref(raw)))
    try:
        if peer.not_elevated(raw):
            yield raw
        else:
            win.require_ok(restrict(raw, LUA_TOKEN, 0, None, 0, None, 0, None, ctypes.byref(limited)))
            try:
                if not peer.not_elevated(limited):
                    raise PermissionError("The runner's restricted token is still elevated.")
                yield limited
            finally:
                win.close_handle(limited)
    finally:
        win.close_handle(raw)


def child_environment(script):
    system = Path(os.environ["SYSTEMROOT"]).resolve(strict=True)
    binaries = system / "System32"
    values = {key: os.environ[key] for key in ("HOME", "USERPROFILE", "LOCALAPPDATA", "TEMP", "TMP", "CODEX_HOME")}
    values.update(SYSTEMROOT=str(system), WINDIR=str(system), COMSPEC=str(binaries / "cmd.exe"),
                  PATH=os.pathsep.join(map(str, (Path(sys.executable).parent, binaries))),
                  PYTHONPATH=str(script.parent.parent / "plugins" / "claudexx"))
    assignments = (f"{name}={value}" for name, value in sorted(values.items()))
    return ctypes.create_unicode_buffer("\0".join(assignments) + "\0\0")


def run_fixture(script, arguments, *, timeout=60):
    script = script.resolve(strict=True)
    args = [sys.executable, "-B", os.fspath(script), *arguments]
    command = ctypes.create_unicode_buffer(subprocess.list2cmdline(args))
    startup = StartupInfo(size=ctypes.sizeof(StartupInfo))
    child = ProcessInfo()
    environment = child_environment(script)
    flags = CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT
    with standard_token() as token:
        win.require_ok(create(token, sys.executable, command, None, None, False, flags,
                              environment, str(script.parent.parent), ctypes.byref(startup), ctypes.byref(child)))
    try:
        status = wait(child.process, int(timeout * 1000))
        if status == WAIT_TIMEOUT:
            win.require_ok(terminate(child.process, 1))
            if wait(child.process, 5000) != WAIT_OBJECT_0:
                raise TimeoutError("The restricted fixture remained active after termination.")
            raise TimeoutError("Disposable standard-token fixture timed out.")
        if status != WAIT_OBJECT_0:
            raise ctypes.WinError(ctypes.get_last_error())
        code = win.DWORD()
        win.require_ok(peer.exit_code(child.process, ctypes.byref(code)))
        return code.value
    finally:
        win.close_handle(child.thread)
        win.close_handle(child.process)


if __name__ == "__main__":
    os.environ["CLAUDEXX_PARENT_ONLY"] = "disposable-sentinel"
    with tempfile.TemporaryDirectory(prefix="cx-limited-") as temporary:
        report = Path(temporary).resolve() / "result.txt"
        code = run_fixture(Path(__file__).with_name("windows_transport_probe.py"), [str(report)])
        if not report.is_file():
            raise RuntimeError(f"The non-elevated fixture did not report a result (exit {code}).")
        print(report.read_text(encoding="utf-8"), end="")
        raise SystemExit(code)
