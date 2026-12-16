"""Identify the Windows desktop environment required for this qualification."""

from dataclasses import asdict, dataclass
import ctypes
from ctypes import wintypes
import json
import os
import struct
import sys

AMD64 = 0x8664
WORKSTATION = 1
WINDOWS_11_BUILD = 22000


@dataclass(frozen=True)
class HostFacts:
    major: int
    build: int
    product_type: int
    native_machine: int
    process_machine: int
    pointer_bytes: int
    elevated: bool
    desktop_session: bool
    interactive: bool
    job_member: bool


def limitations(host):
    reasons = []
    if host.product_type != WORKSTATION or host.major != 10 or host.build < WINDOWS_11_BUILD:
        reasons.append("requires Windows 11 Workstation")
    if (host.native_machine, host.process_machine, host.pointer_bytes) != (AMD64, 0, 8):
        reasons.append("requires native x64 Windows and x64 Python")
    if host.elevated:
        reasons.append("requires a non-elevated account")
    if not host.desktop_session or not host.interactive:
        reasons.append("requires an interactive desktop terminal")
    return reasons


def facts():
    if sys.platform != "win32":
        raise RuntimeError("The host is not native Windows.")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)

    def bind(library, name, result, *arguments):
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments
        return function

    def checked(result):
        if not result:
            raise ctypes.WinError(ctypes.get_last_error())

    boolean, handle, dword = wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD
    u16p, dwordp = ctypes.POINTER(wintypes.USHORT), ctypes.POINTER(dword)
    get_current_process = bind(kernel, "GetCurrentProcess", handle)
    wow64_info = bind(kernel, "IsWow64Process2", boolean, handle, u16p, u16p)
    process_session = bind(kernel, "ProcessIdToSessionId", boolean, dword, dwordp)
    process_in_job = bind(kernel, "IsProcessInJob", boolean, handle, handle, ctypes.POINTER(boolean))
    open_token = bind(security, "OpenProcessToken", boolean, handle, dword, ctypes.POINTER(handle))
    token_information = bind(security, "GetTokenInformation", boolean, handle, ctypes.c_int,
                             ctypes.c_void_p, dword, dwordp)
    close_handle = bind(kernel, "CloseHandle", boolean, handle)

    current = get_current_process()
    process_machine, native_machine = wintypes.USHORT(), wintypes.USHORT()
    session, in_job = dword(), boolean()
    checked(wow64_info(current, ctypes.byref(process_machine), ctypes.byref(native_machine)))
    checked(process_session(os.getpid(), ctypes.byref(session)))
    checked(process_in_job(current, None, ctypes.byref(in_job)))

    token = handle()
    checked(open_token(current, 0x0008, ctypes.byref(token)))
    try:
        elevated, size = dword(), dword()
        checked(token_information(token, 20, ctypes.byref(elevated), ctypes.sizeof(elevated), ctypes.byref(size)))
        if size.value != ctypes.sizeof(elevated):
            raise RuntimeError("Unexpected token elevation record.")
    finally:
        checked(close_handle(token))
    version = sys.getwindowsversion()
    major, _, build = version.platform_version
    return HostFacts(major, build, version.product_type, native_machine.value, process_machine.value,
                     struct.calcsize("P"), bool(elevated.value), session.value != 0,
                     sys.stdin.isatty() and sys.stdout.isatty(), bool(in_job.value))


def main():
    try:
        observed = facts()
    except (AttributeError, OSError, RuntimeError) as error:
        print(json.dumps({"inspection": False, "error_type": type(error).__name__}))
        return 2
    reasons = limitations(observed)
    print(json.dumps({"inspection": True, "host": asdict(observed), "limitations": reasons}, sort_keys=True))
    return 2 if reasons else 0


if __name__ == "__main__":
    raise SystemExit(main())
