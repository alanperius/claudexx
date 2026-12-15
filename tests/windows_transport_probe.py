"""Exercise the Windows kernel peer API using only disposable AF_UNIX sockets."""

from contextlib import contextmanager
import ctypes
from pathlib import Path
import os
import select
import socket
import subprocess
import sys
import tempfile
import unittest

from codexp_cli import transport, windows_files as win, windows_peer as peer


bind = win.api(peer.network, "bind", ctypes.c_int, ctypes.c_size_t, win.PTR, ctypes.c_int)
accept = win.api(peer.network, "accept", ctypes.c_size_t, ctypes.c_size_t, win.PTR, win.PTR)
INVALID_SOCKET = ctypes.c_size_t(-1).value


@contextmanager
def listener(path):
    address = peer.unix_address(path)
    with socket.socket(peer.AF_UNIX) as server:
        if bind(server.fileno(), ctypes.byref(address), ctypes.sizeof(address)) != 0:
            raise ctypes.WinError(peer.socket_error())
        server.listen(1)
        yield server


class WindowsEndpoint(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="cx-")
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.directory = self.home / "app-server-control"
        self.endpoint = self.directory / transport.CONTROL_SOCKET
        with win.private_root(self.directory, create=True):
            pass

    def test_regular_entry_is_not_a_daemon_endpoint(self):
        self.assertIsNone(transport.daemon_socket(self.home))
        win.new_private_file(self.endpoint)
        with self.assertRaises(transport.TransferError):
            transport.daemon_socket(self.home)

    def test_socket_with_a_grant_to_everyone_is_rejected(self):
        with listener(self.endpoint):
            self.assertEqual(transport.daemon_socket(self.home), self.endpoint)
            result = subprocess.run(["icacls", str(self.endpoint), "/grant", "*S-1-1-0:(R)"],
                                    check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
            self.assertEqual(result.returncode, 0)
            with self.assertRaises(transport.TransferError):
                transport.daemon_socket(self.home)
        self.endpoint.unlink(missing_ok=True)

    def test_reports_connected_pid_and_requires_non_elevated_tokens(self):
        with listener(self.endpoint) as server, socket.socket(peer.AF_UNIX) as client:
            client.settimeout(4)
            self.assertEqual(transport.daemon_socket(self.home), self.endpoint)
            with peer.endpoint_guard(self.endpoint):
                started = peer.time_before_connect()
                peer.connect(client, self.endpoint)
                ready, _, _ = select.select([server], [], [], 4)
                self.assertEqual(ready, [server])
                connected = accept(server.fileno(), None, None)
                if connected == INVALID_SOCKET:
                    raise ctypes.WinError(peer.socket_error())
                with socket.socket(peer.AF_UNIX, socket.SOCK_STREAM, fileno=connected):
                    self.assertEqual(peer.socket_peer_id(client), os.getpid())
                    with peer.process_token(win.current_process()) as token:
                        elevated = not peer.not_elevated(token)
                    if elevated:
                        with self.assertRaisesRegex(PermissionError, "non-elevated"):
                            peer.verify_peer(client, started)
                    else:
                        peer.verify_peer(client, started)
                    with self.assertRaisesRegex(PermissionError, "changed"):
                        peer.verify_peer(client, 0)
        self.endpoint.unlink(missing_ok=True)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        # The restricted child has no console handles. Publish only test results.
        with Path(sys.argv.pop(1)).open("w", encoding="utf-8", buffering=1) as report:
            forbidden = ("KEY", "TOKEN", "CREDENTIAL", "AUTH", "PARENT_ONLY")
            if any(word in key.upper() for key in os.environ for word in forbidden):
                report.write("The restricted fixture received unexpected environment names.\n")
                raise SystemExit(1)
            with peer.process_token(win.current_process()) as token:
                if not peer.not_elevated(token):
                    raise PermissionError("Expected the fixture to use the restricted runner token.")
            unittest.main(testRunner=unittest.TextTestRunner(stream=report))
    else:
        unittest.main()
