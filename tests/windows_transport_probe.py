"""Exercise the Windows kernel peer API using only disposable AF_UNIX sockets."""

from pathlib import Path
import os
import socket
import subprocess
import tempfile
import unittest

from codexp_cli import transport, windows_files as win, windows_peer as peer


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
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(os.fspath(self.endpoint))
            server.listen(1)
            result = subprocess.run(["icacls", str(self.endpoint), "/grant", "*S-1-1-0:(R)"],
                                    check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
            self.assertEqual(result.returncode, 0)
            with self.assertRaises(transport.TransferError):
                transport.daemon_socket(self.home)
        self.endpoint.unlink(missing_ok=True)

    def test_reports_connected_pid_and_requires_non_elevated_tokens(self):
        with socket.socket(socket.AF_UNIX) as server, socket.socket(socket.AF_UNIX) as client:
            server.bind(os.fspath(self.endpoint))
            server.listen(1)
            self.assertEqual(transport.daemon_socket(self.home), self.endpoint)
            with peer.endpoint_guard(self.endpoint):
                started = peer.time_before_connect()
                client.connect(os.fspath(self.endpoint))
                accepted, _ = server.accept()
                with accepted:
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
    unittest.main()
