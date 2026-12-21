"""Private NTFS files, pinned directories and byte-range locks for Windows."""

from contextlib import contextmanager, ExitStack, nullcontext
import ctypes
from ctypes import wintypes
import msvcrt
import os
from pathlib import Path
import re
import uuid
from typing import NamedTuple

from .platform_paths import acquire_lock

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
security = ctypes.WinDLL("advapi32", use_last_error=True)

INVALID_HANDLE = ctypes.c_void_p(-1).value
FILE_ATTRIBUTE_DIRECTORY = 0x10
FILE_ATTRIBUTE_REPARSE_POINT = 0x400
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
FILE_SHARE_READ = 1
FILE_SHARE_READ_WRITE = 3
FILE_SHARE_DELETE = 4
FILE_LIST_DIRECTORY = 1
FILE_READ_ATTRIBUTES = 0x80
DELETE = 0x10000
READ_CONTROL = 0x20000
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
CREATE_NEW = 1
OPEN_EXISTING = 3
OPEN_ALWAYS = 4
FILE_TYPE_DISK = 1
DRIVE_FIXED = 3
ERROR_ALREADY_EXISTS = 183
ERROR_INSUFFICIENT_BUFFER = 122
ERROR_LOCK_VIOLATION = 33
LOCKFILE_FAIL_IMMEDIATELY = 1
LOCKFILE_EXCLUSIVE_LOCK = 2
TOKEN_QUERY = 8
TOKEN_USER = 1
DACL_AND_OWNER = 5
DACL_PROTECTED = 0x1000
FILE_ALL_ACCESS = 0x1F01FF
ACL_SIZE_INFORMATION = 2
DUPLICATE_SAME_ACCESS = 2
FILE_BASIC_INFO = 0
FILE_RENAME_INFO = 3
FILE_DISPOSITION_INFO = 4
FILE_ID_INFO = 18


class FileInformation(ctypes.Structure):
    _fields_ = [
        ("attributes", wintypes.DWORD),
        ("creation", wintypes.FILETIME),
        ("access", wintypes.FILETIME),
        ("write", wintypes.FILETIME),
        ("volume", wintypes.DWORD),
        ("size_high", wintypes.DWORD),
        ("size_low", wintypes.DWORD),
        ("links", wintypes.DWORD),
        ("index_high", wintypes.DWORD),
        ("index_low", wintypes.DWORD),
    ]


class SecurityAttributes(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("descriptor", ctypes.c_void_p), ("inherit", wintypes.BOOL)]


class AclSize(ctypes.Structure):
    _fields_ = [("count", wintypes.DWORD), ("used", wintypes.DWORD), ("free", wintypes.DWORD)]


class AceHead(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("size", wintypes.WORD)]


class BasicInformation(ctypes.Structure):
    _fields_ = [("creation", ctypes.c_longlong), ("access", ctypes.c_longlong),
                ("write", ctypes.c_longlong), ("change", ctypes.c_longlong), ("attributes", wintypes.DWORD)]


class FileIdInformation(ctypes.Structure):
    _fields_ = [("volume", ctypes.c_uint64), ("file_id", ctypes.c_ubyte * 16)]


class FileRename(ctypes.Structure):
    _fields_ = [("replace", wintypes.DWORD), ("root", wintypes.HANDLE),
                ("length", wintypes.DWORD), ("name", wintypes.WCHAR * 1)]


class Overlapped(ctypes.Structure):
    _fields_ = [
        ("internal", ctypes.c_size_t),
        ("internal_high", ctypes.c_size_t),
        ("offset", wintypes.DWORD),
        ("offset_high", wintypes.DWORD),
        ("event", wintypes.HANDLE),
    ]


class Identity(NamedTuple):
    volume: int
    index: int


def api(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


BOOL, DWORD, HANDLE, WIDE = wintypes.BOOL, wintypes.DWORD, wintypes.HANDLE, wintypes.LPCWSTR
OUT_DWORD = ctypes.POINTER(DWORD)
PTR = ctypes.c_void_p
OUT_PTR = ctypes.POINTER(PTR)
close_handle = api(kernel, "CloseHandle", BOOL, HANDLE)
open_handle = api(kernel, "CreateFileW", HANDLE, WIDE, DWORD, DWORD, PTR, DWORD, DWORD, HANDLE)
create_directory = api(kernel, "CreateDirectoryW", BOOL, WIDE, ctypes.POINTER(SecurityAttributes))
file_type = api(kernel, "GetFileType", DWORD, HANDLE)
file_info = api(kernel, "GetFileInformationByHandle", BOOL, HANDLE, ctypes.POINTER(FileInformation))
drive_type = api(kernel, "GetDriveTypeW", DWORD, WIDE)
volume_information = api(kernel, "GetVolumeInformationW", BOOL, WIDE, wintypes.LPWSTR, DWORD,
                         OUT_DWORD, OUT_DWORD, OUT_DWORD, wintypes.LPWSTR, DWORD)
lock_bytes = api(kernel, "LockFileEx", BOOL, HANDLE, DWORD, DWORD, DWORD, DWORD, ctypes.POINTER(Overlapped))
unlock_bytes = api(kernel, "UnlockFileEx", BOOL, HANDLE, DWORD, DWORD, DWORD, ctypes.POINTER(Overlapped))
current_process = api(kernel, "GetCurrentProcess", HANDLE)
duplicate_handle = api(kernel, "DuplicateHandle", BOOL, HANDLE, HANDLE, HANDLE,
                       ctypes.POINTER(HANDLE), DWORD, BOOL, DWORD)
get_file_info = api(kernel, "GetFileInformationByHandleEx", BOOL, HANDLE, ctypes.c_int, PTR, DWORD)
set_file_info = api(kernel, "SetFileInformationByHandle", BOOL, HANDLE, ctypes.c_int, PTR, DWORD)
local_free = api(kernel, "LocalFree", PTR, PTR)
open_token = api(security, "OpenProcessToken", BOOL, HANDLE, DWORD, ctypes.POINTER(HANDLE))
token_info = api(security, "GetTokenInformation", BOOL, HANDLE, DWORD, PTR, DWORD, OUT_DWORD)
sid_as_string = api(security, "ConvertSidToStringSidW", BOOL, PTR, OUT_PTR)
equal_sid = api(security, "EqualSid", BOOL, PTR, PTR)
make_descriptor = api(security, "ConvertStringSecurityDescriptorToSecurityDescriptorW", BOOL, WIDE,
                      DWORD, OUT_PTR, OUT_DWORD)
get_security = api(security, "GetSecurityInfo", DWORD, HANDLE, DWORD, DWORD, OUT_PTR, OUT_PTR,
                   OUT_PTR, OUT_PTR, OUT_PTR)
descriptor_control = api(security, "GetSecurityDescriptorControl", BOOL, PTR,
                         ctypes.POINTER(wintypes.WORD), OUT_DWORD)
get_acl_info = api(security, "GetAclInformation", BOOL, PTR, PTR, DWORD, DWORD)
get_ace = api(security, "GetAce", BOOL, PTR, DWORD, OUT_PTR)


def require_ok(result):
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())


def local_ntfs(path):
    path = Path(path)
    if (not path.is_absolute() or not re.fullmatch(r"[a-zA-Z]:", path.drive)
            or any(part in (".", "..") or part.endswith((".", " "))
                   or re.search(r'[<>:"|?*\x00-\x1f]', part)
                   or re.fullmatch(r"(?i)(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])",
                                   part.partition(".")[0].rstrip())
                   for part in path.parts[1:])):
        raise ValueError("Choose an absolute local path without Windows aliases or streams.")
    if drive_type(path.anchor) != DRIVE_FIXED:
        raise ValueError("Choose a path on a fixed local NTFS volume.")
    filesystem = ctypes.create_unicode_buffer(32)
    require_ok(volume_information(path.anchor, None, 0, None, None, None, filesystem, len(filesystem)))
    if filesystem.value != "NTFS":
        raise ValueError("Choose a path on a fixed local NTFS volume.")
    return path


def native_path(path):
    return "\\\\?\\" + str(path)


@contextmanager
def opened(path, *, directory=False, disposition=OPEN_EXISTING, writable=False, publish=False):
    access = READ_CONTROL | FILE_READ_ATTRIBUTES | (FILE_LIST_DIRECTORY if directory else GENERIC_READ)
    if writable:
        access |= GENERIC_WRITE
    share = FILE_SHARE_READ_WRITE
    if publish:
        access |= DELETE
        share = FILE_SHARE_READ
    flags = FILE_FLAG_OPEN_REPARSE_POINT | (FILE_FLAG_BACKUP_SEMANTICS if directory else 0)
    attributes = owner_attributes(directory=False) if disposition != OPEN_EXISTING else nullcontext(None)
    with attributes as security_attributes:
        handle = open_handle(native_path(path), access, share, security_attributes,
                             disposition, flags, None)
        if handle in (None, INVALID_HANDLE):
            raise ctypes.WinError(ctypes.get_last_error())
    try:
        info = file_information(handle)
        if (file_type(handle) != FILE_TYPE_DISK
                or bool(info.attributes & FILE_ATTRIBUTE_DIRECTORY) != directory
                or info.attributes & FILE_ATTRIBUTE_REPARSE_POINT
                or (not directory and info.links != 1)):
            raise ValueError("Unexpected Windows file type, reparse point, or hard link.")
        yield handle, Identity(info.volume, info.index_high << 32 | info.index_low)
    finally:
        close_handle(handle)


@contextmanager
def pinned_directory(path):
    path = local_ntfs(path)
    with ExitStack() as stack:
        for directory in (*reversed(path.parents), path):
            handle, identity = stack.enter_context(opened(directory, directory=True))
        yield handle, identity


def directory_identity(handle):
    info = FileIdInformation()
    require_ok(get_file_info(handle, FILE_ID_INFO, ctypes.byref(info), ctypes.sizeof(info)))
    index = int.from_bytes(info.file_id, "little")
    if not info.volume or not index:
        raise ValueError("The Windows directory did not provide a stable file identity.")
    return Identity(info.volume, index)


def rollout_in_home(rollout, home):
    """Compare local directory identities even when Codex supplies an extended path."""
    if rollout.startswith("\\\\?\\"):
        rollout = rollout[4:]
        # Removing the prefix must not reinterpret a device, stream or path component.
        if "/" in rollout or any(part in ("", ".", "..") for part in rollout.split("\\")[1:]):
            return False
    rollout = local_ntfs(rollout)
    home = local_ntfs(home)
    depth = len(rollout.parts) - len(home.parts)
    if depth < 1:
        return False
    ancestor = rollout.parents[depth - 1]
    with pinned_directory(rollout.parent), pinned_directory(home) as (home_handle, _):
        with opened(ancestor, directory=True) as (ancestor_handle, _):
            if directory_identity(ancestor_handle) != directory_identity(home_handle):
                return False
        # Match the underlying file and refuse reparse points or hard links.
        with opened(rollout):
            return True


@contextmanager
def token_user(token):
    size = DWORD()
    if token_info(token, TOKEN_USER, None, 0, ctypes.byref(size)):
        raise ValueError("The token user buffer length was not reported.")
    if ctypes.get_last_error() != ERROR_INSUFFICIENT_BUFFER or not size.value:
        raise ctypes.WinError(ctypes.get_last_error())
    buffer = ctypes.create_string_buffer(size.value)
    require_ok(token_info(token, TOKEN_USER, buffer, size, ctypes.byref(size)))
    yield ctypes.cast(buffer, OUT_PTR).contents


@contextmanager
def current_user():
    token = HANDLE()
    require_ok(open_token(current_process(), TOKEN_QUERY, ctypes.byref(token)))
    try:
        with token_user(token) as user:
            yield user
    finally:
        close_handle(token)


def require_private(handle, *, protected=False, owner_only=False):
    owner, dacl, descriptor = PTR(), PTR(), PTR()
    result = get_security(handle, 1, DACL_AND_OWNER, ctypes.byref(owner), None,
                          ctypes.byref(dacl), None, ctypes.byref(descriptor))
    if result:
        raise ctypes.WinError(result)
    try:
        with current_user() as user:
            if not owner or not equal_sid(owner, user):
                raise ValueError("The Windows file belongs to a different user.")
            if owner_only:
                return
            if not dacl:
                raise ValueError("Expected a private access list.")
            control, revision = wintypes.WORD(), DWORD()
            require_ok(descriptor_control(descriptor, ctypes.byref(control), ctypes.byref(revision)))
            if protected and not control.value & DACL_PROTECTED:
                raise ValueError("The private root has an inherited access list.")
            size = AclSize()
            require_ok(get_acl_info(dacl, ctypes.byref(size), ctypes.sizeof(size), ACL_SIZE_INFORMATION))
            if size.count != 1:
                raise ValueError("A private Windows file must grant only its owner access.")
            ace = PTR()
            require_ok(get_ace(dacl, 0, ctypes.byref(ace)))
            header = AceHead.from_address(ace.value)
            if (header.kind != 0 or header.flags & 8 or header.size < 20
                    or DWORD.from_address(ace.value + 4).value != FILE_ALL_ACCESS
                    or not equal_sid(ace.value + 8, user)):
                raise ValueError("Unexpected access rule on a private Windows file.")
    finally:
        local_free(descriptor)


@contextmanager
def owner_attributes(*, directory):
    with current_user() as user:
        sid_pointer, descriptor = PTR(), PTR()
        require_ok(sid_as_string(user, ctypes.byref(sid_pointer)))
        try:
            sid = ctypes.wstring_at(sid_pointer)
        finally:
            local_free(sid_pointer)
        inheritance = "OICI" if directory else ""
        sddl = f"O:{sid}D:P(A;{inheritance};FA;;;{sid})"
        require_ok(make_descriptor(sddl, 1, ctypes.byref(descriptor), None))
        try:
            attributes = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False)
            yield ctypes.byref(attributes)
        finally:
            local_free(descriptor)


@contextmanager
def private_root_handle(path, *, create=False):
    path = local_ntfs(path)
    if path == path.parent:
        raise ValueError("Select a dedicated state directory.")
    with pinned_directory(path.parent):
        if create:
            with owner_attributes(directory=True) as attributes:
                if not create_directory(native_path(path), attributes):
                    error = ctypes.get_last_error()
                    if error != ERROR_ALREADY_EXISTS:
                        raise ctypes.WinError(error)
        with opened(path, directory=True) as (handle, identity):
            require_private(handle, protected=True)
            yield handle, identity


@contextmanager
def private_root(path, *, create=False):
    with private_root_handle(path, create=create) as (_, identity):
        yield identity


@contextmanager
def locked_file(path, *, shared=False, wait=0, on_wait=None):
    path = local_ntfs(path)
    with private_root(path.parent), opened(path, disposition=OPEN_ALWAYS, writable=True) as (handle, identity):
        require_private(handle)
        address = Overlapped()
        flags = LOCKFILE_FAIL_IMMEDIATELY | (0 if shared else LOCKFILE_EXCLUSIVE_LOCK)
        def try_lock():
            if not lock_bytes(handle, flags, 0, 1, 0, ctypes.byref(address)):
                error = ctypes.get_last_error()
                if error == ERROR_LOCK_VIOLATION:
                    raise BlockingIOError(error, "The private file is already locked.")
                raise ctypes.WinError(error)

        acquire_lock(try_lock, wait=wait, on_wait=on_wait)
        try:
            yield identity
        finally:
            require_ok(unlock_bytes(handle, 0, 1, 0, ctypes.byref(address)))


@contextmanager
def binary_stream(handle, *, writable=False):
    process, duplicate = current_process(), HANDLE()
    require_ok(duplicate_handle(process, handle, process, ctypes.byref(duplicate), 0,
                                False, DUPLICATE_SAME_ACCESS))
    try:
        descriptor = msvcrt.open_osfhandle(duplicate.value, os.O_BINARY | os.O_NOINHERIT
                                           | (os.O_RDWR if writable else os.O_RDONLY))
    except BaseException:
        close_handle(duplicate)
        raise
    # Unbuffered reads observe current bytes when verifying a growing transcript.
    with os.fdopen(descriptor, "r+b" if writable else "rb", buffering=0) as stream:
        yield stream


@contextmanager
def source_stream(path, *, projects_root=None):
    path = local_ntfs(path)
    with ExitStack() as stack:
        if projects_root is None:
            stack.enter_context(pinned_directory(path.parent))
        else:
            allowed, _ = stack.enter_context(pinned_directory(projects_root))
            actual, _ = stack.enter_context(pinned_directory(path.parent.parent))
            if directory_identity(allowed) != directory_identity(actual):
                raise PermissionError("The Windows transcript is outside the selected Claude projects directory.")
            stack.enter_context(opened(path.parent, directory=True))
        handle, identity = stack.enter_context(opened(path))
        require_private(handle, owner_only=True)
        with binary_stream(handle) as stream:
            yield stream, identity


@contextmanager
def private_file(path):
    path = local_ntfs(path)
    with private_root(path.parent), opened(path) as (handle, identity):
        require_private(handle)
        yield identity


def optional_private_identity(path):
    try:
        with opened(path) as (handle, identity):
            require_private(handle)
            return identity
    except FileNotFoundError:
        return None


def rename_open_file(handle, destination, *, replace):
    name = native_path(destination).encode("utf-16-le")
    size = max(ctypes.sizeof(FileRename), FileRename.name.offset + len(name) + 2)
    data = ctypes.create_string_buffer(size)
    header = FileRename.from_buffer(data)
    header.replace = replace
    header.length = len(name)
    ctypes.memmove(ctypes.addressof(data) + FileRename.name.offset, name, len(name))
    require_ok(set_file_info(handle, FILE_RENAME_INFO, data, size))


def mark_for_deletion(handle):
    delete = ctypes.c_ubyte(1)
    require_ok(set_file_info(handle, FILE_DISPOSITION_INFO, ctypes.byref(delete), ctypes.sizeof(delete)))


def atomic_write(path, data):
    """Publish bytes in a pinned private directory while the caller owns its write lock."""
    path = local_ntfs(path)
    temporary = path.with_name(f".state-{uuid.uuid4().hex}")
    with private_root(path.parent):
        previous = optional_private_identity(path)
        with opened(temporary, disposition=CREATE_NEW, writable=True, publish=True) as (handle, _):
            try:
                require_private(handle)
                with binary_stream(handle, writable=True) as stream:
                    remaining = memoryview(data)
                    while remaining:
                        written = stream.write(remaining)
                        if not written:
                            raise OSError("Could not finish writing the private state file.")
                        remaining = remaining[written:]
                    os.fsync(stream.fileno())
                if optional_private_identity(path) != previous:
                    raise ValueError("The private state file changed before publication.")
                rename_open_file(handle, path, replace=previous is not None)
            except BaseException:
                mark_for_deletion(handle)
                raise


def new_private_file(path):
    with private_root(path.parent), opened(path, disposition=CREATE_NEW, writable=True) as (handle, identity):
        require_private(handle)
        return identity


def publish_private_file(source, destination, expected):
    if source.parent != destination.parent:
        raise ValueError("The staged archive must share the destination directory.")
    with private_root(source.parent), opened(source, writable=True, publish=True) as (handle, identity):
        require_private(handle)
        if identity != expected:
            raise ValueError("The staged archive changed before publication.")
        with binary_stream(handle, writable=True) as stream:
            os.fsync(stream.fileno())
        rename_open_file(handle, destination, replace=optional_private_identity(destination) is not None)


def basic_information(handle):
    information = BasicInformation()
    require_ok(get_file_info(handle, FILE_BASIC_INFO, ctypes.byref(information), ctypes.sizeof(information)))
    return information


def file_information(handle):
    info = FileInformation()
    require_ok(file_info(handle, ctypes.byref(info)))
    return info
