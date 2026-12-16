"""Experimental ordinary-user test harness for GitHub-hosted disposable runners."""

import argparse
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import time
from uuid import uuid4

import windows_standard_token as fixture
from codexp_cli import windows_files as win, windows_peer as peer

USER_PRIV_USER = 1
UF_SCRIPT = 0x0001
UF_NORMAL_ACCOUNT = 0x0200
LOGON32_LOGON_INTERACTIVE = 2
LOGON32_PROVIDER_DEFAULT = 0
CREATE_SUSPENDED = 4
JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION = 1
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000


class UserInfo(ctypes.Structure):
    _fields_ = [("name", win.WIDE), ("password", win.PTR), ("password_age", win.DWORD),
                ("privilege", win.DWORD), ("home", win.WIDE), ("comment", win.WIDE),
                ("flags", win.DWORD), ("script", win.WIDE)]


class BasicJobLimits(ctypes.Structure):
    _fields_ = [("process_time", ctypes.c_longlong), ("job_time", ctypes.c_longlong), ("flags", win.DWORD),
                ("min_memory", ctypes.c_size_t), ("max_memory", ctypes.c_size_t), ("max_processes", win.DWORD),
                ("affinity", ctypes.c_size_t), ("priority", win.DWORD), ("scheduling", win.DWORD)]


class JobAccounting(ctypes.Structure):
    _fields_ = [("cpu_time", ctypes.c_longlong * 4), ("page_faults", win.DWORD),
                ("processes", win.DWORD), ("active_processes", win.DWORD), ("terminated_processes", win.DWORD)]


class JobLimits(ctypes.Structure):
    _fields_ = [("basic", BasicJobLimits), ("io", ctypes.c_ulonglong * 6),
                ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]


net = ctypes.WinDLL("Netapi32", use_last_error=True)
add_user = win.api(net, "NetUserAdd", win.DWORD, win.WIDE, win.DWORD, win.PTR, win.OUT_DWORD)
remove_user = win.api(net, "NetUserDel", win.DWORD, win.WIDE, win.WIDE)
logon = win.api(win.security, "LogonUserW", win.BOOL, win.WIDE, win.WIDE, win.WIDE,
                win.DWORD, win.DWORD, ctypes.POINTER(win.HANDLE))
create_with_logon = win.api(win.security, "CreateProcessWithLogonW", win.BOOL, win.WIDE, win.WIDE, win.WIDE,
                            win.DWORD, win.WIDE, wintypes.LPWSTR, win.DWORD, win.PTR, win.WIDE,
                            ctypes.POINTER(fixture.StartupInfo), ctypes.POINTER(fixture.ProcessInfo))
create_job = win.api(win.kernel, "CreateJobObjectW", win.HANDLE, win.PTR, win.WIDE)
set_job = win.api(win.kernel, "SetInformationJobObject", win.BOOL, win.HANDLE, ctypes.c_int, win.PTR, win.DWORD)
query_job = win.api(win.kernel, "QueryInformationJobObject", win.BOOL, win.HANDLE, ctypes.c_int,
                    win.PTR, win.DWORD, win.OUT_DWORD)
assign = win.api(win.kernel, "AssignProcessToJobObject", win.BOOL, win.HANDLE, win.HANDLE)
resume = win.api(win.kernel, "ResumeThread", win.DWORD, win.HANDLE)
terminate_job = win.api(win.kernel, "TerminateJobObject", win.BOOL, win.HANDLE, wintypes.UINT)


def require_hosted_fixture():
    expected = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted", "RUNNER_OS": "Windows",
                "GITHUB_REPOSITORY": "alanperius/claudexx", "GITHUB_REPOSITORY_ID": "1496798655",
                "GITHUB_REF": "refs/heads/ci/windows-arm64-runtime", "GITHUB_EVENT_NAME": "push",
                "RUNNER_ARCH": "ARM64"}
    if any(os.environ.get(key) != value for key, value in expected.items()):
        raise PermissionError("This fixture may only run directly on the official disposable hosted branch.")
    if Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True) != Path.cwd().resolve(strict=True):
        raise PermissionError("Run the fixture from the hosted checkout.")


def token_sid(token):
    with win.token_user(token) as user:
        text = win.PTR()
        win.require_ok(win.sid_as_string(user, ctypes.byref(text)))
        try:
            return ctypes.wstring_at(text)
        finally:
            win.local_free(text)


@contextmanager
def temporary_account():
    require_hosted_fixture()
    name = f"cx_{uuid4().hex[:16]}"
    password = ctypes.create_unicode_buffer("aA7!" + secrets.token_urlsafe(27))
    info = UserInfo(name=name, password=ctypes.addressof(password), privilege=USER_PRIV_USER,
                    flags=UF_NORMAL_ACCOUNT | UF_SCRIPT)
    parameter = win.DWORD()
    try:
        error = add_user(None, 1, ctypes.byref(info), ctypes.byref(parameter))
        if error:
            raise ctypes.WinError(error)
        try:
            token = win.HANDLE()
            win.require_ok(logon(name, ".", password, LOGON32_LOGON_INTERACTIVE,
                                 LOGON32_PROVIDER_DEFAULT, ctypes.byref(token)))
            try:
                if not peer.not_elevated(token):
                    raise PermissionError("The disposable user received an elevated token.")
                sid = token_sid(token)
                if re.fullmatch(r"S-1-[0-9]+(?:-[0-9]+)+", sid) is None:
                    raise PermissionError("The disposable user did not provide a valid SID.")
                with peer.process_token(win.current_process()) as local:
                    if sid == token_sid(local):
                        raise PermissionError("The disposable user reused the runner identity.")
                yield name, password, sid
            finally:
                win.close_handle(token)
        except BaseException as exc:
            error = remove_user(None, name)
            if error:
                exc.add_note(str(ctypes.WinError(error)))
            raise
        else:
            error = remove_user(None, name)
            if error:
                raise ctypes.WinError(error)
    finally:
        ctypes.memset(ctypes.addressof(password), 0, ctypes.sizeof(password))


def end_job(handle):
    accounting = JobAccounting()
    deadline = time.monotonic() + 5
    terminated = False
    while True:
        win.require_ok(query_job(handle, JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION, ctypes.byref(accounting),
                                 ctypes.sizeof(accounting), None))
        if not accounting.active_processes:
            return
        if not terminated:
            win.require_ok(terminate_job(handle, 1))
            terminated = True
        if time.monotonic() >= deadline:
            raise TimeoutError("Disposable Windows job remained active after termination.")
        time.sleep(0.05)


@contextmanager
def dispose_job(handle):
    try:
        yield
    except BaseException as exc:
        try:
            end_job(handle)
        except OSError as cleanup:
            exc.add_note(str(cleanup))
        raise
    else:
        end_job(handle)


@contextmanager
def fixture_job():
    handle = create_job(None, None)
    with fixture.close_after(handle, win.close_handle):
        limits = JobLimits()
        limits.basic.flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win.require_ok(set_job(handle, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)))
        with dispose_job(handle):
            yield handle


def run_on_desktop(account, script, arguments, env, desktop, *, deadline_ms=60_000):
    name, password, _ = account
    executable = str(Path(sys.executable).resolve(strict=True))
    script = Path(script).resolve(strict=True)
    command = ctypes.create_unicode_buffer(subprocess.list2cmdline([executable, "-B", str(script), *arguments]))
    entries = sorted(env.items(), key=lambda entry: entry[0].upper())
    environment = ctypes.create_unicode_buffer("\0".join(f"{key}={value}" for key, value in entries) + "\0\0")
    child = fixture.ProcessInfo()
    startup = fixture.StartupInfo(size=ctypes.sizeof(fixture.StartupInfo), desktop=desktop)
    flags = CREATE_SUSPENDED | fixture.CREATE_NO_WINDOW | fixture.CREATE_UNICODE_ENVIRONMENT
    with fixture_job() as job:
        win.require_ok(create_with_logon(name, ".", password, 0, executable, command, flags, environment,
                                         str(script.parent.parent), ctypes.byref(startup), ctypes.byref(child)))
        try:
            win.require_ok(assign(job, child.process))
            if resume(child.thread) == 0xFFFFFFFF:
                raise ctypes.WinError(ctypes.get_last_error())
            result = fixture.wait(child.process, deadline_ms)
            if result == fixture.WAIT_TIMEOUT:
                raise TimeoutError("Disposable ordinary-user fixture timed out.")
            if result != fixture.WAIT_OBJECT_0:
                raise ctypes.WinError(ctypes.get_last_error())
            code = win.DWORD()
            win.require_ok(peer.exit_code(child.process, ctypes.byref(code)))
            return code.value
        except BaseException as exc:
            try:
                if fixture.wait(child.process, 0) != fixture.WAIT_OBJECT_0:
                    win.require_ok(fixture.terminate(child.process, 1))
                    if fixture.wait(child.process, 5000) != fixture.WAIT_OBJECT_0:
                        raise TimeoutError("The disposable fixture remained active after termination.")
            except OSError as cleanup:
                exc.add_note(str(cleanup))
            raise
        finally:
            win.close_handle(child.thread)
            win.close_handle(child.process)


@contextmanager
def guest_directories(guest_sid):
    parent = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root = parent / ("cx-" + uuid4().hex[:8])
    with peer.process_token(win.current_process()) as token:
        owner = token_sid(token)
    descriptor = win.PTR()
    sddl = f"O:{owner}D:P(A;OICI;FA;;;{owner})(A;OICI;FA;;;{guest_sid})"
    win.require_ok(win.make_descriptor(sddl, 1, ctypes.byref(descriptor), None))
    try:
        attributes = win.SecurityAttributes(ctypes.sizeof(win.SecurityAttributes), descriptor, False)
        win.require_ok(win.create_directory(win.native_path(root), ctypes.byref(attributes)))
    finally:
        win.local_free(descriptor)
    try:
        env = {"CLAUDEXX_HOSTED_FIXTURE_ROOT": str(root)}
        for name, folder in (("HOME", "home"), ("USERPROFILE", "home"), ("APPDATA", "roaming"), ("LOCALAPPDATA", "local"),
                             ("TEMP", "tmp"), ("TMP", "tmp"), ("CODEX_HOME", "codex")):
            directory = root / folder
            directory.mkdir(exist_ok=True)
            env[name] = str(directory)
        system = Path(os.environ["SYSTEMROOT"]).resolve(strict=True)
        binaries = system / "System32"
        env.update(SYSTEMROOT=str(system), WINDIR=str(system), SYSTEMDRIVE=system.drive, COMSPEC=str(binaries / "cmd.exe"),
                   PATH=os.pathsep.join(map(str, (Path(sys.executable).parent, binaries))),
                   PYTHONPATH=str(Path.cwd() / "plugins" / "claudexx"))
        with win.pinned_directory(root):
            yield root, env
    except Exception as exc:
        exc.add_note("Fixture directory cleanup deferred to hosted runner teardown.")
        raise
    else:
        remove_guest_directories(root)


def remove_guest_directories(root):
    """Clear the read-only flag only on Git pack files created by the HTTPS test."""
    checkout = root / "public HTTPS fixture"
    pack_dirs = (
        checkout / "codex" / ".tmp" / "marketplaces" / "claudexx-local" / ".git" / "objects" / "pack",
        checkout / "direct-checkout" / ".git" / "objects" / "pack",
    )

    def remove_readonly_pack(function, filename, error):
        path = Path(filename)
        if (function is not os.unlink or not isinstance(error, PermissionError)
                or getattr(error, "winerror", None) != 5 or path.parent not in pack_dirs
                or not re.fullmatch(r"pack-(?:[0-9a-f]{40}|[0-9a-f]{64})\.(?:idx|pack|rev)", path.name)):
            raise error
        with win.pinned_directory(path.parent):
            with win.opened(path):
                attributes = path.lstat().st_file_attributes
                if not attributes & stat.FILE_ATTRIBUTE_READONLY:
                    raise error
                os.chmod(path, stat.S_IWRITE)
            function(filename)

    shutil.rmtree(root, onexc=remove_readonly_pack)


if __name__ == "__main__":
    require_hosted_fixture()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--claude", type=Path)
    parser.add_argument("--rounds", type=int, choices=range(11), default=0)
    parser.add_argument("--diagnose-hook", action="store_true")
    arguments = parser.parse_args()
    if bool(arguments.codex) != bool(arguments.claude):
        parser.error("Provide both pinned official binaries or neither.")
    if arguments.rounds and not arguments.codex:
        parser.error("Round trips require both pinned official binaries.")
    if arguments.diagnose_hook and not arguments.rounds:
        parser.error("Hook diagnostics require the isolated round-trip fixture.")
    binaries = []
    script = Path(__file__).with_name("windows_transport_probe.py")
    if arguments.codex:
        fixture_root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
        binaries = [path.resolve(strict=True) for path in (arguments.codex, arguments.claude)]
        if any(not path.is_relative_to(fixture_root) or path.suffix.lower() != ".exe" for path in binaries):
            parser.error("Only official executable fixtures staged in runner temp may be used.")
        script = script.with_name("windows_native_preflight.py")
    with temporary_account() as account, guest_directories(account[2]) as (root, env):
        with fixture.fixture_desktop(account[2]) as desktop:
            report = root / "result.txt"
            inputs = [str(report), *map(str, binaries)]
            if arguments.rounds:
                wheels = [fixture_root / "claudexx-windows-native" / name for name in ("pyte.whl", "wcwidth.whl")]
                if any(not wheel.is_file() or wheel.resolve(strict=True) != wheel for wheel in wheels):
                    parser.error("Round trips require the two staged fixture wheels.")
                env["PYTHONPATH"] += os.pathsep + os.pathsep.join(map(str, wheels))
                inputs += ["--rounds", str(arguments.rounds)]
            if arguments.diagnose_hook:
                inputs.append("--diagnose-hook")
            deadline = 480_000 if arguments.rounds else 180_000
            code = run_on_desktop(account, script, inputs, env, desktop, deadline_ms=deadline)
            if not report.is_file():
                raise RuntimeError(f"The ordinary-user fixture did not report a result (exit 0x{code:08x}).")
            print(report.read_text(encoding="utf-8"), end="")
            if code:
                raise RuntimeError(f"The ordinary-user fixture failed (exit 0x{code:08x}).")
