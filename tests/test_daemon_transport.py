"""Exercise the local daemon checks without touching installed agents or their data."""

import base64
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, call, patch

from codexp_cli import codexp, history, transport


@contextmanager
def unix_fixture(path, respond):
    errors = []
    with socket.socket(socket.AF_UNIX) as listener:
        try:
            listener.bind(str(path))
        except PermissionError as exc:
            raise unittest.SkipTest("The test sandbox denied a disposable Unix socket") from exc
        listener.listen(1)
        listener.settimeout(3)

        def serve():
            try:
                client, _ = listener.accept()
                with client:
                    client.settimeout(3)
                    respond(client)
            except Exception as exc:
                errors.append(exc)

        thread = threading.Thread(target=serve)
        thread.start()
        try:
            yield
        finally:
            thread.join(4)
            if thread.is_alive() or errors:
                raise AssertionError("Test-only Unix socket failed") from (errors[0] if errors else None)


def upgrade(client, stream, trailing_frame=b''):
    keys = [line.partition(b":")[2].strip() for line in iter(stream.readline, b"\r\n")
            if line.lower().startswith(b"sec-websocket-key:")]
    accept = base64.b64encode(hashlib.sha1(keys[0] + transport.WEBSOCKET_GUID).digest())
    client.sendall(b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\n"
                   b"Upgrade: websocket\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n" + trailing_frame)


def frame(payload, opcode=1, final=True):
    assert len(payload) < 126
    return bytes(((0x80 if final else 0) | opcode, len(payload))) + payload


def read_client_frame(stream):
    opcode, length = stream.read(2)
    assert length & 0x80, "Client frames must be masked"
    length &= 0x7F
    if length == 126:
        length = struct.unpack("!H", stream.read(2))[0]
    mask = stream.read(4)
    payload = bytes(byte ^ mask[index & 3] for index, byte in enumerate(stream.read(length)))
    return opcode & 0x0F, payload


class AppServerCleanup(unittest.TestCase):
    def owned_server(self):
        server = codexp.AppServer("fixture", Path("."))
        server.process = Mock()
        server.web_socket = None
        server.reader = Mock(ident=1)
        server.reader.is_alive.return_value = False
        return server

    def test_waits_are_bounded_and_cleanup_does_not_replace_the_transfer_error(self):
        server = self.owned_server()
        server.process.wait.side_effect = subprocess.TimeoutExpired("fictional", 1)
        primary = history.TransferError("fixture request interrupted")
        with self.assertRaises(history.TransferError) as caught:
            try:
                raise primary
            finally:
                server.__exit__(*sys.exc_info())
        self.assertIs(caught.exception, primary)
        self.assertEqual(server.process.wait.call_args_list, [call(timeout=5), call(timeout=3), call(timeout=2)])
        server.process.terminate.assert_called_once_with()
        server.process.kill.assert_called_once_with()
        server.reader.join.assert_called_once_with(timeout=2)
        server.process.stdout.close.assert_not_called()

    def test_exiting_does_not_close_a_pipe_owned_by_a_reader_still_waiting(self):
        server = self.owned_server()
        server.reader.is_alive.return_value = True
        with self.assertRaisesRegex(history.TransferError, "did not shut down"):
            server.__exit__(None, None, None)
        server.process.wait.assert_called_once_with(timeout=5)
        server.reader.join.assert_called_once_with(timeout=2)
        server.process.stdout.close.assert_not_called()

    def test_failed_reader_start_reaps_only_the_new_process(self):
        process = Mock()
        start_failure = OSError("fixture thread start failed")
        reader = Mock(ident=None)
        reader.start.side_effect = start_failure
        with (patch.object(codexp.subprocess, "Popen", return_value=process),
              patch.object(codexp.threading, "Thread", return_value=reader),
              self.assertRaises(OSError) as caught):
            with codexp.AppServer("fixture", Path(".")):
                self.fail("Started the failed reader.")
        self.assertIs(caught.exception, start_failure)
        process.stdin.close.assert_called_once_with()
        process.wait.assert_called_once_with(timeout=5)
        process.stdout.close.assert_called_once_with()
        process.terminate.assert_not_called()
        reader.join.assert_not_called()

    def test_reader_closes_its_own_output_and_signals_eof(self):
        server = self.owned_server()
        server.process.stdout = io.StringIO('{"method": "fixture"}\n')
        server.read_stream()
        self.assertEqual(server.messages.get_nowait(), {"method": "fixture"})
        self.assertIsNone(server.messages.get_nowait())
        self.assertTrue(server.process.stdout.closed)


@unittest.skipUnless(hasattr(os, "geteuid"), "Unix socket checks")
class DaemonTransport(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="clx-ws-", dir="/tmp")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def test_expired_operation_neither_launches_nor_sends_a_request(self):
        server = codexp.AppServer("unused", self.root, deadline=time.monotonic() - 1)
        with (patch.object(codexp.subprocess, "Popen") as launch,
              patch.object(server, "request") as initialize):
            with self.assertRaisesRegex(history.TransferError, "deadline"):
                with server:
                    self.fail("An expired operation opened a process.")
            launch.assert_not_called()
            initialize.assert_not_called()
        with patch.object(server, "send") as send:
            with self.assertRaisesRegex(history.TransferError, "deadline"):
                server.request("thread/read", {})
            send.assert_not_called()

    def test_partial_upgrade_respects_the_operation_deadline(self):
        endpoint = self.root / "partial.sock"
        received = threading.Event()

        def wait_for_close(client):
            with client.makefile("rb") as stream:
                while stream.readline().strip():
                    pass
                client.sendall(b"HTTP/1.1 101 Switching Protocols\r\nConnection: Up")
                received.set()
                assert stream.read() == b""

        with (unix_fixture(endpoint, wait_for_close),
              patch.object(transport, "daemon_socket", return_value=endpoint),
              patch.object(codexp.subprocess, "Popen") as launch):
            deadline = time.monotonic() + 0.5
            with self.assertRaisesRegex(history.TransferError, "deadline"):
                with codexp.AppServer("unused", self.root, {"CODEX_HOME": str(self.root)}, use_daemon=True,
                                     deadline=deadline):
                    self.fail("Accepted an incomplete upgrade.")
            self.assertLess(time.monotonic(), deadline + 0.65)
            self.assertTrue(received.is_set())
            launch.assert_not_called()

    def test_upgrade_preserves_a_frame_buffered_with_the_last_header(self):
        endpoint = self.root / "buffered.sock"
        session_event = b'{"method":"fixture/ready"}'

        def report(client):
            with client.makefile("rb") as stream:
                upgrade(client, stream, frame(session_event))
                assert stream.read() == b""

        with unix_fixture(endpoint, report):
            connection = transport.UnixWebSocket(endpoint)
            try:
                self.assertEqual(next(connection.messages()), session_event.decode("ascii"))
            finally:
                connection.close()

    def test_existing_untrusted_endpoint_does_not_spawn_a_writer(self):
        control = self.root / "app-server-control"
        control.mkdir(mode=0o700)
        endpoint = control / transport.CONTROL_SOCKET
        self.assertIsNone(transport.daemon_socket(self.root))
        endpoint.symlink_to(self.root / "unrelated.sock")
        with patch.object(codexp.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(history.TransferError, "unexpected path"):
                with codexp.AppServer("unused", self.root, {"CODEX_HOME": str(self.root)}, use_daemon=True):
                    self.fail("Connected to an untrusted endpoint")
            launch.assert_not_called()

    def test_existing_daemon_link_keeps_native_writer_in_standalone_resume(self):
        thread = "478474e3-1c25-499f-88ba-929cc5072485"
        with patch.object(codexp.subprocess, "check_output") as help_text:
            args = codexp.interactive_command("codex", thread, self.root, {}, use_daemon=True)
            self.assertEqual(args, ["codex", "resume", thread, "-C", str(self.root)])
            help_text.assert_not_called()

    def test_bad_upgrade_does_not_fall_back_to_stdio(self):
        endpoint = self.root / "invalid.sock"

        def deny(client):
            with client.makefile("rb") as stream:
                while stream.readline().strip():
                    pass
            client.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")

        with (unix_fixture(endpoint, deny), patch.object(transport, "daemon_socket", return_value=endpoint),
              patch.object(codexp.subprocess, "Popen") as launch):
            with self.assertRaisesRegex(history.TransferError, "WebSocket handshake"):
                with codexp.AppServer("unused", self.root, {"CODEX_HOME": str(self.root)}, use_daemon=True):
                    self.fail("Accepted a rejected handshake")
            launch.assert_not_called()

    def test_wrong_service_identity_receives_only_initialize(self):
        endpoint = self.root / "wrong-home.sock"
        requests = []

        def report(client):
            with client.makefile("rb") as stream:
                upgrade(client, stream)
                opcode, payload = read_client_frame(stream)
                assert opcode == 1
                requests.append(json.loads(payload)["method"])
                reply = json.dumps({"id": 1, "result": {"userAgent": "codex-tui/0.177.4",
                                   "platformFamily": "unix", "codexHome": "/tmp/unrelated"}}).encode()
                client.sendall(frame(reply[:64], final=False) + frame(reply[64:], opcode=0))
                assert stream.read() == b""

        with (unix_fixture(endpoint, report), patch.object(transport, "daemon_socket", return_value=endpoint),
              patch.object(codexp.subprocess, "Popen") as launch):
            with self.assertRaisesRegex(history.TransferError, "service identity"):
                with codexp.AppServer("unused", self.root, {"CODEX_HOME": str(self.root)}, use_daemon=True):
                    self.fail("Accepted a daemon for another Codex home")
            launch.assert_not_called()
        self.assertEqual(requests, ["initialize"])
