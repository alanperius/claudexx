"""Local WebSocket transport for the native Codex daemon's AF_UNIX endpoint."""

import base64
import ctypes
import hashlib
import os
from pathlib import Path
import select
import socket
import stat
import struct
import sys
import threading
import time

from .history import TransferError

if sys.platform == "win32":
    from . import windows_peer
else:
    windows_peer = None


CONTROL_SOCKET = "app-server-control.sock"
WEBSOCKET_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_MESSAGE = 32 * 1024 * 1024


def daemon_socket(home):
    """Find the same protected rendezvous as `codex resume`, without starting a daemon."""
    directory = home / "app-server-control"
    link = directory / CONTROL_SOCKET
    error = "The Codex control socket has an unexpected path, owner, or permissions."
    if windows_peer:
        try:
            with windows_peer.endpoint_guard(link):
                return link
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            raise TransferError(error) from exc
    try:
        parent_info = directory.lstat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise TransferError(error) from exc
    uid = os.geteuid()
    if not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_uid != uid or parent_info.st_mode & 0o022:
        raise TransferError(error)
    try:
        info = link.lstat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise TransferError(error) from exc
    if not stat.S_ISLNK(info.st_mode) or info.st_uid != uid:
        raise TransferError(error)

    # Match the native client: the digest is of the canonical parent plus the rendezvous filename.
    digest = hashlib.sha256(os.fsencode(directory.resolve(strict=True) / CONTROL_SOCKET)).hexdigest()
    pool = Path("/tmp") / f"codex-daemon-{uid}"
    try:
        # macOS names /tmp and its physical /private/tmp target interchangeably.
        physical_pool = Path("/tmp").resolve(strict=True) / pool.name
        target = physical_pool / digest
        if Path(os.readlink(link)) not in (pool / digest, target):
            raise TransferError(error)
        pool_info, socket_info = physical_pool.lstat(), target.lstat()
        if (not stat.S_ISDIR(pool_info.st_mode) or pool_info.st_uid != uid
                or stat.S_IMODE(pool_info.st_mode) != 0o700
                or not stat.S_ISSOCK(socket_info.st_mode) or socket_info.st_uid != uid
                or stat.S_IMODE(socket_info.st_mode) != 0o600):
            raise TransferError(error)
    except OSError as exc:
        raise TransferError(error) from exc
    return target


def peer_uid(connection):
    getpeereid = getattr(connection, "getpeereid", None)
    if getpeereid:
        return getpeereid()[0]
    if sys.platform == "darwin":
        uid, gid = ctypes.c_uint(), ctypes.c_uint()
        if ctypes.CDLL(None).getpeereid(connection.fileno(), ctypes.byref(uid), ctypes.byref(gid)) != 0:
            raise OSError("Could not verify Unix peer credentials")
        return uid.value
    if hasattr(socket, "SO_PEERCRED"):
        credentials = struct.Struct("=iII")
        return credentials.unpack(connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, credentials.size))[1]
    raise OSError("Unix peer credentials unavailable on this platform")


def time_remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("The local Codex daemon exceeded its deadline.")
    return remaining


class UnixWebSocket:
    def __init__(self, path, *, deadline=None):
        self.lock = threading.Lock()
        family = windows_peer.AF_UNIX if windows_peer else socket.AF_UNIX
        self.socket = socket.socket(family)
        self.stream = None
        self.deadline = deadline
        handshake_deadline = time.monotonic() + 4
        if deadline is not None:
            handshake_deadline = min(handshake_deadline, deadline)
        try:
            if windows_peer:
                with windows_peer.endpoint_guard(path):
                    self.socket.settimeout(time_remaining(handshake_deadline))
                    started = windows_peer.time_before_connect()
                    windows_peer.connect(self.socket, path)
                    windows_peer.verify_peer(self.socket, started)
            else:
                self.socket.settimeout(time_remaining(handshake_deadline))
                self.socket.connect(os.fspath(path))
                if peer_uid(self.socket) != os.geteuid():
                    raise OSError("Unexpected Unix peer")
            self.stream = self.socket.makefile("rb")
            self.handshake(handshake_deadline)
        except TimeoutError as exc:
            self.close()
            raise TransferError("The local Codex daemon did not connect before the deadline. "
                                "No transfer was sent.") from exc
        except (OSError, ValueError) as exc:
            self.close()
            raise TransferError("The local Codex daemon failed its WebSocket handshake. No transfer was sent.") from exc
        except BaseException:
            self.close()
            raise

    def upgrade_line(self, limit, deadline):
        line = bytearray()
        while len(line) < limit:
            self.socket.settimeout(time_remaining(deadline))
            # Peek may wait for one socket read. Consume only buffered bytes so
            # progress on a header cannot reset the overall handshake budget.
            buffered = self.stream.peek(1)
            if not buffered:
                raise ValueError("Incomplete upgrade response")
            available = min(len(buffered), limit - len(line))
            end = buffered.find(b"\n", 0, available)
            if end != -1:
                line.extend(self.stream.read(end + 1))
                return bytes(line)
            line.extend(self.stream.read(available))
        raise ValueError("Upgrade response line is too large")

    def handshake(self, deadline):
        key = base64.b64encode(os.urandom(16))
        self.socket.settimeout(time_remaining(deadline))
        self.socket.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\nConnection: Upgrade\r\n"
                            b"Upgrade: websocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: " + key + b"\r\n\r\n")
        status = self.upgrade_line(512, deadline).split()
        if status[:2] != [b"HTTP/1.1", b"101"]:
            raise ValueError("Invalid upgrade status")
        headers = {}
        remaining = 8192
        while remaining:
            line = self.upgrade_line(remaining, deadline)
            if line == b"\r\n":
                break
            if not line.endswith(b"\r\n") or b":" not in line:
                raise ValueError("Invalid upgrade headers")
            name, value = line.split(b":", 1)
            headers.setdefault(name.lower(), []).append(value.strip())
            remaining -= len(line)
        else:
            raise ValueError("Upgrade headers are too large")
        accept = base64.b64encode(hashlib.sha1(key + WEBSOCKET_GUID).digest())
        connection = [token.strip() for value in headers.get(b"connection", []) for token in value.lower().split(b",")]
        if (headers.get(b"sec-websocket-accept") != [accept]
                or [value.lower() for value in headers.get(b"upgrade", [])] != [b"websocket"]
                or b"upgrade" not in connection or b"sec-websocket-extensions" in headers
                or b"sec-websocket-protocol" in headers):
            raise ValueError("Unexpected WebSocket negotiation")
        time_remaining(deadline)
        self.socket.settimeout(None)
        if windows_peer:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, 1000)

    def write(self, payload, opcode=1):
        size = len(payload)
        if size > MAX_MESSAGE:
            raise ValueError("WebSocket message too large")
        mask = os.urandom(4)
        if size <= 125:
            header = bytes((0x80 | opcode, 0x80 | size))
        elif size <= 65535:
            header = struct.pack("!BBH", 0x80 | opcode, 0xFE, size)
        else:
            header = struct.pack("!BBQ", 0x80 | opcode, 0xFF, size)
        masked = bytes(value ^ mask[index & 3] for index, value in enumerate(payload))
        frame = memoryview(header + mask + masked)
        with self.lock:
            deadline = time.monotonic() + 10
            if self.deadline is not None:
                deadline = min(deadline, self.deadline)
            while frame:
                if not select.select([], [self.socket], [], time_remaining(deadline))[1]:
                    raise TimeoutError("Codex daemon write timed out")
                try:
                    sent = self.socket.send(frame, getattr(socket, "MSG_DONTWAIT", 0))
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Codex daemon write timed out") from None
                    continue
                if not sent:
                    raise BrokenPipeError("Codex daemon disconnected")
                frame = frame[sent:]

    def exact(self, count):
        data = self.stream.read(count)
        if len(data) != count:
            raise EOFError
        return data

    def messages(self):
        chunks = bytearray()
        fragmented = False
        while True:
            start, end = self.exact(2)
            opcode, final = start & 0x0F, bool(start & 0x80)
            size = end & 0x7F
            if start & 0x70 or end & 0x80 or opcode >= 8 and (not final or size > 125):
                raise ValueError("Invalid WebSocket frame")
            if size == 126:
                size = struct.unpack("!H", self.exact(2))[0]
            elif size == 127:
                size = struct.unpack("!Q", self.exact(8))[0]
            if size > MAX_MESSAGE or opcode < 8 and size + len(chunks) > MAX_MESSAGE:
                raise ValueError("WebSocket response too large")
            data = self.exact(size)
            if opcode == 8:
                return
            if opcode == 9:
                self.write(data, opcode=10)
                continue
            if opcode == 10:
                continue
            if opcode != (0 if fragmented else 1):
                raise ValueError("Unexpected WebSocket opcode")
            chunks.extend(data)
            fragmented = not final
            if final:
                yield chunks.decode("utf-8")
                chunks.clear()

    def disconnect(self):
        try:
            self.socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def close(self):
        self.disconnect()
        if self.stream is not None:
            self.stream.close()
        self.socket.close()
