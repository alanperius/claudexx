"""Bounded ConPTY driver for disposable native-agent tests."""

import _winapi
from contextlib import ExitStack
import ctypes
from ctypes import wintypes
import msvcrt
import os
import queue
import subprocess
import threading

from codexp_cli import windows_files as win
from windows_standard_token import ProcessInfo, StartupInfo

EXTENDED_STARTUPINFO_PRESENT = 0x00080000
CREATE_UNICODE_ENVIRONMENT = 0x00000400
PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016


class Coord(ctypes.Structure):
    _fields_ = [("columns", ctypes.c_short), ("rows", ctypes.c_short)]


class ExtendedStartupInfo(ctypes.Structure):
    _fields_ = [("startup", StartupInfo), ("attributes", win.PTR)]


create_console = win.api(win.kernel, "CreatePseudoConsole", ctypes.c_long, Coord, win.HANDLE,
                         win.HANDLE, win.DWORD, ctypes.POINTER(win.HANDLE))
close_console = win.api(win.kernel, "ClosePseudoConsole", None, win.HANDLE)
attributes_init = win.api(win.kernel, "InitializeProcThreadAttributeList", win.BOOL, win.PTR,
                          win.DWORD, win.DWORD, ctypes.POINTER(ctypes.c_size_t))
attributes_set = win.api(win.kernel, "UpdateProcThreadAttribute", win.BOOL, win.PTR, win.DWORD,
                         ctypes.c_size_t, win.PTR, ctypes.c_size_t, win.PTR, win.PTR)
attributes_free = win.api(win.kernel, "DeleteProcThreadAttributeList", None, win.PTR)
create_process = win.api(win.kernel, "CreateProcessW", win.BOOL, win.WIDE, wintypes.LPWSTR, win.PTR,
                         win.PTR, win.BOOL, win.DWORD, win.PTR, win.WIDE,
                         ctypes.POINTER(ExtendedStartupInfo), ctypes.POINTER(ProcessInfo))


class PseudoTerminal:
    def __init__(self, arguments, cwd, env, *, columns=142, rows=42):
        self.closed = False
        self.output = queue.Queue(maxsize=256)
        self.overflow = False
        self.resources = ExitStack()
        try:
            with ExitStack() as initializing:
                input_read, input_write = _winapi.CreatePipe(None, 0)
                initializing.callback(_winapi.CloseHandle, input_read)
                self.resources.callback(_winapi.CloseHandle, input_write)
                output_read, output_write = _winapi.CreatePipe(None, 0)
                initializing.callback(_winapi.CloseHandle, output_write)
                self.resources.callback(_winapi.CloseHandle, output_read)
                console = win.HANDLE()
                if create_console(Coord(columns, rows), input_read, output_write, 0, ctypes.byref(console)) != 0:
                    raise OSError("Could not create the disposable Windows pseudoconsole.")
                self.resources.callback(close_console, console)
            self.input = input_write
            self.reader = threading.Thread(target=self.read_output, args=(output_read,), daemon=True)
            self.reader.start()
            self.child = self.spawn(arguments, cwd, env, console)
        except BaseException:
            self.resources.close()
            raise

    @staticmethod
    def spawn(arguments, cwd, env, console):
        with ExitStack() as stack:
            size = ctypes.c_size_t()
            attributes_init(None, 1, 0, ctypes.byref(size))
            attributes = ctypes.create_string_buffer(size.value)
            win.require_ok(attributes_init(attributes, 1, 0, ctypes.byref(size)))
            stack.callback(attributes_free, attributes)
            win.require_ok(attributes_set(attributes, 0, PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE,
                                          console, ctypes.sizeof(console), None, None))
            startup = ExtendedStartupInfo(StartupInfo(size=ctypes.sizeof(ExtendedStartupInfo)),
                                          ctypes.addressof(attributes))
            command = ctypes.create_unicode_buffer(subprocess.list2cmdline(arguments))
            entries = sorted(env.items(), key=lambda pair: pair[0].upper())
            environment = ctypes.create_unicode_buffer("\0".join(f"{key}={value}" for key, value in entries) + "\0\0")
            child = ProcessInfo()
            flags = EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT
            win.require_ok(create_process(arguments[0], command, None, None, False, flags, environment, str(cwd),
                                          ctypes.byref(startup), ctypes.byref(child)))
            win.close_handle(child.thread)
            return child.process

    def read_output(self, handle):
        while True:
            try:
                data, result = _winapi.ReadFile(handle, 4096)
            except OSError:
                break
            if result or not data:
                break
            try:
                self.output.put_nowait(data)
            except queue.Full:
                self.overflow = True
        self.closed = True

    def read(self, timeout=0.1):
        if self.overflow:
            raise AssertionError("Disposable Windows terminal exceeded the output buffer.")
        try:
            return self.output.get(timeout=timeout)
        except queue.Empty:
            return b""

    def send(self, value):
        finished = queue.Queue(maxsize=1)

        def write():
            try:
                result, error = _winapi.WriteFile(self.input, value)
                if result != len(value) or error:
                    raise OSError("The Windows terminal write was incomplete.")
                finished.put(None)
            except OSError as exc:
                finished.put(exc)

        writer = threading.Thread(target=write, daemon=True)
        writer.start()
        try:
            error = finished.get(timeout=5)
        except queue.Empty:
            raise TimeoutError("The Windows terminal did not accept the write in time.") from None
        if error is not None:
            raise error

    def close(self):
        try:
            if _winapi.WaitForSingleObject(self.child, 0) != _winapi.WAIT_OBJECT_0:
                _winapi.TerminateProcess(self.child, 1)
                if _winapi.WaitForSingleObject(self.child, 3000) != _winapi.WAIT_OBJECT_0:
                    raise TimeoutError("The disposable console process remained active.")
        finally:
            _winapi.CloseHandle(self.child)
            self.resources.close()
            self.reader.join(timeout=3)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
