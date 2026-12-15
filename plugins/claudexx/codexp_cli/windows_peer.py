"""Checks for a protected, same-user native Codex Windows endpoint."""

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import os
import select
import socket

from . import windows_files as win

AF_UNIX = 1
UNIX_PATH_BYTES = 108
WSAEWOULDBLOCK = 10035
SIO_AF_UNIX_GETPEERPID = 0x58000100
IO_REPARSE_TAG_AF_UNIX = 0x80000023
FILE_ATTRIBUTE_TAG_INFO = 9
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_ELEVATION = 20
STILL_ACTIVE = 259

network = ctypes.WinDLL("ws2_32")
peer_ioctl = win.api(network, "WSAIoctl", ctypes.c_int, ctypes.c_size_t, win.DWORD,
                     win.PTR, win.DWORD, win.PTR, win.DWORD, win.OUT_DWORD, win.PTR, win.PTR)
socket_error = win.api(network, "WSAGetLastError", ctypes.c_int)
connect_socket = win.api(network, "connect", ctypes.c_int, ctypes.c_size_t, win.PTR, ctypes.c_int)
open_process = win.api(win.kernel, "OpenProcess", win.HANDLE, win.DWORD, win.BOOL, win.DWORD)
exit_code = win.api(win.kernel, "GetExitCodeProcess", win.BOOL, win.HANDLE, win.OUT_DWORD)
precise_time = win.api(win.kernel, "GetSystemTimePreciseAsFileTime", None, ctypes.POINTER(wintypes.FILETIME))
process_times = win.api(win.kernel, "GetProcessTimes", win.BOOL, win.HANDLE,
                        *[ctypes.POINTER(wintypes.FILETIME)] * 4)
file_info_ex = win.api(win.kernel, "GetFileInformationByHandleEx", win.BOOL, win.HANDLE,
                       ctypes.c_int, win.PTR, win.DWORD)


class UnixAddress(ctypes.Structure):
    _fields_ = [("family", wintypes.USHORT), ("path", ctypes.c_char * UNIX_PATH_BYTES)]


def unix_address(path):
    encoded = os.fsencode(path)
    if len(encoded) >= UNIX_PATH_BYTES or b"\x00" in encoded:
        raise ValueError("The Windows Codex home is too long for its native control socket.")
    return UnixAddress(AF_UNIX, encoded)


def connect(connection, path):
    # Windows provides AF_UNIX even when Python was built without sockaddr_un support.
    address = unix_address(path)
    if connect_socket(connection.fileno(), ctypes.byref(address), ctypes.sizeof(address)) == 0:
        return
    error = socket_error()
    if error != WSAEWOULDBLOCK:
        raise ctypes.WinError(error)
    _, writable, failed = select.select([], [connection], [connection], connection.gettimeout())
    if not writable and not failed:
        raise TimeoutError("The Windows control socket did not connect in time.")
    error = connection.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
    if error or failed:
        raise ctypes.WinError(error or WSAEWOULDBLOCK)


class AttributeTag(ctypes.Structure):
    _fields_ = [("attributes", win.DWORD), ("tag", win.DWORD)]


def attributes(path):
    share = win.FILE_SHARE_READ_WRITE | win.FILE_SHARE_DELETE
    access = win.FILE_READ_ATTRIBUTES | win.READ_CONTROL
    handle = win.open_handle(win.native_path(path), access, share, None,
                             win.OPEN_EXISTING, win.FILE_FLAG_OPEN_REPARSE_POINT, None)
    if handle in (None, win.INVALID_HANDLE):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        info = AttributeTag()
        win.require_ok(file_info_ex(handle, FILE_ATTRIBUTE_TAG_INFO, ctypes.byref(info), ctypes.sizeof(info)))
        if info.tag != IO_REPARSE_TAG_AF_UNIX or info.attributes & win.FILE_ATTRIBUTE_DIRECTORY:
            raise PermissionError("Expected a native Windows AF_UNIX socket.")
        win.require_private(handle)
        location = win.FileInformation()
        win.require_ok(win.file_info(handle, ctypes.byref(location)))
        return win.Identity(location.volume, location.index_high << 32 | location.index_low)
    finally:
        win.close_handle(handle)


@contextmanager
def endpoint_guard(path):
    with win.private_root(path.parent):
        identity = attributes(path)
        yield
        if attributes(path) != identity:
            raise PermissionError("The Windows control socket changed during connection setup.")


def filetime(value):
    return value.dwHighDateTime << 32 | value.dwLowDateTime


def time_before_connect():
    result = wintypes.FILETIME()
    precise_time(ctypes.byref(result))
    return filetime(result)


def socket_peer_id(connection):
    process_id, returned = win.DWORD(), win.DWORD()
    result = peer_ioctl(connection.fileno(), SIO_AF_UNIX_GETPEERPID, None, 0,
                        ctypes.byref(process_id), ctypes.sizeof(process_id), ctypes.byref(returned), None, None)
    if result != 0:
        raise ctypes.WinError(socket_error())
    # Windows Server can return a PID with zero bytes reported by WSAIoctl.
    if not process_id.value or returned.value not in (0, ctypes.sizeof(process_id)):
        raise PermissionError("The local Windows socket did not identify its peer.")
    return process_id.value


@contextmanager
def process_token(process):
    token = win.HANDLE()
    win.require_ok(win.open_token(process, win.TOKEN_QUERY, ctypes.byref(token)))
    try:
        yield token
    finally:
        win.close_handle(token)


def not_elevated(token):
    elevated, size = win.DWORD(), win.DWORD()
    win.require_ok(win.token_info(token, TOKEN_ELEVATION, ctypes.byref(elevated),
                                 ctypes.sizeof(elevated), ctypes.byref(size)))
    return size.value == ctypes.sizeof(elevated) and not elevated.value


def verify_peer(connection, started):
    pid = socket_peer_id(connection)
    process = open_process(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    win.require_ok(process)
    try:
        created, closed, kernel, user = (wintypes.FILETIME() for _ in range(4))
        win.require_ok(process_times(process, ctypes.byref(created), ctypes.byref(closed),
                                     ctypes.byref(kernel), ctypes.byref(user)))
        if not 0 < filetime(created) <= started:
            raise PermissionError("The Windows socket peer changed during connection setup.")
        with process_token(win.current_process()) as local, process_token(process) as remote:
            if not (not_elevated(local) and not_elevated(remote)):
                raise PermissionError("The Windows control socket requires non-elevated clients.")
            with win.token_user(local) as caller, win.token_user(remote) as peer:
                if not win.equal_sid(caller, peer):
                    raise PermissionError("The Windows control socket belongs to a different user.")
        code = win.DWORD()
        win.require_ok(exit_code(process, ctypes.byref(code)))
        if code.value != STILL_ACTIVE or socket_peer_id(connection) != pid:
            raise PermissionError("The Windows socket peer is no longer available.")
    finally:
        win.close_handle(process)
