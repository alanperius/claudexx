"""Copy a single launch command to the Windows text clipboard."""

import ctypes
from ctypes import wintypes

from .windows_files import api, kernel

user = ctypes.WinDLL("user32", use_last_error=True)
HWND = wintypes.HWND
HANDLE = wintypes.HANDLE
BOOL = wintypes.BOOL
UINT = wintypes.UINT
PTR = ctypes.c_void_p
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 2
HWND_MESSAGE = HWND(-3)

create_window = api(user, "CreateWindowExW", HWND, wintypes.DWORD, wintypes.LPCWSTR,
                    wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                    ctypes.c_int, HWND, HANDLE, HANDLE, PTR)
destroy_window = api(user, "DestroyWindow", BOOL, HWND)
open_clipboard = api(user, "OpenClipboard", BOOL, HWND)
empty_clipboard = api(user, "EmptyClipboard", BOOL)
close_clipboard = api(user, "CloseClipboard", BOOL)
set_data = api(user, "SetClipboardData", HANDLE, UINT, HANDLE)
get_data = api(user, "GetClipboardData", HANDLE, UINT)
allocate = api(kernel, "GlobalAlloc", HANDLE, UINT, ctypes.c_size_t)
free = api(kernel, "GlobalFree", HANDLE, HANDLE)
lock = api(kernel, "GlobalLock", PTR, HANDLE)
unlock = api(kernel, "GlobalUnlock", BOOL, HANDLE)
size = api(kernel, "GlobalSize", ctypes.c_size_t, HANDLE)


def copy_command(text):
    if not text or len(text.splitlines()) != 1 or any(ord(char) < 32 or ord(char) == 127 for char in text):
        return False
    try:
        data = text.encode("utf-16-le") + b"\x00\x00"
    except UnicodeError:
        return False
    window = create_window(0, "STATIC", None, 0, 0, 0, 0, 0, HWND_MESSAGE, None, None, None)
    if not window:
        return False
    memory = None
    try:
        memory = allocate(GMEM_MOVEABLE, len(data))
        if not memory:
            return False
        address = lock(memory)
        if not address:
            return False
        try:
            ctypes.memmove(address, data, len(data))
        finally:
            unlock(memory)
        if not open_clipboard(window):
            return False
        try:
            verified = False
            if empty_clipboard() and set_data(CF_UNICODETEXT, memory):
                memory = None  # Windows now owns the allocation.
                handle = get_data(CF_UNICODETEXT)
                if handle and size(handle) >= len(data):
                    address = lock(handle)
                    if address:
                        try:
                            verified = ctypes.string_at(address, len(data)) == data
                        finally:
                            unlock(handle)
        finally:
            closed = close_clipboard()
        return bool(verified and closed)
    finally:
        if memory:
            free(memory)
        destroy_window(window)
