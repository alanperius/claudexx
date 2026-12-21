import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sys

ROOT = Path(__file__).absolute().parent
SCRATCH = ROOT / "temp"


def require(condition, label):
    if not condition:
        raise ValueError(label)


def native_machine():
    require(sys.platform == "win32" and sys.version_info[:3] == (3, 12, 10), "python-pin")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    current = kernel.GetCurrentProcess
    current.argtypes = ()
    current.restype = wintypes.HANDLE
    native = kernel.IsWow64Process2
    native.argtypes = wintypes.HANDLE, ctypes.POINTER(ctypes.c_ushort), ctypes.POINTER(ctypes.c_ushort)
    native.restype = wintypes.BOOL
    process_machine = ctypes.c_ushort()
    system_machine = ctypes.c_ushort()
    require(native(current(), ctypes.byref(process_machine), ctypes.byref(system_machine))
            and process_machine.value == 0 and system_machine.value == 0x8664
            and ctypes.sizeof(ctypes.c_void_p) == 8, "windows-amd64")
    in_job = kernel.IsProcessInJob
    in_job.argtypes = wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)
    in_job.restype = wintypes.BOOL
    member = wintypes.BOOL()
    require(in_job(current(), None, ctypes.byref(member)) and member.value, "guest-job")
    require(Path(sys.executable).resolve(strict=True) == Path(os.environ["CLAUDEXX_PINNED_PYTHON"]),
            "python-location")
    require(Path(os.environ["TMP"]).resolve(strict=True) == SCRATCH
            and Path(os.environ["CLAUDEXX_HOSTED_FIXTURE_ROOT"]).resolve(strict=True) == ROOT.parent,
            "fixture-scratch")
    return current()


def process_peak(process):
    class MemoryCounters(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("faults", wintypes.DWORD)]
        _fields_ += [(key, ctypes.c_size_t) for key in ("peak_ws", "ws", "peak_paged", "paged",
                                                      "peak_nonpaged", "nonpaged", "pagefile",
                                                      "peak_pagefile", "private")]
    counters = MemoryCounters()
    counters.size = ctypes.sizeof(counters)
    query = ctypes.WinDLL("psapi", use_last_error=True).GetProcessMemoryInfo
    query.argtypes = wintypes.HANDLE, ctypes.POINTER(MemoryCounters), wintypes.DWORD
    query.restype = wintypes.BOOL
    require(query(process, ctypes.byref(counters), counters.size), "process-memory")
    return counters.peak_ws
