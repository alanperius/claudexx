"""Exercise preflight failure boundaries with inert fixture processes."""

from pathlib import Path
import subprocess
import unittest
from unittest.mock import MagicMock, patch

import windows_native_preflight as fixture


class ForegroundPreflightTest(unittest.TestCase):
    def test_disappearing_endpoint_blocks_a_stdio_fallback(self):
        home = Path.cwd() / "fake-codex-home"
        server_endpoint = home / "app-server-control" / "app-server-control.sock"
        process = MagicMock()
        process.poll.return_value = None
        with (patch.object(fixture.transport, "daemon_socket", side_effect=[server_endpoint, None]),
              patch.object(fixture.codexp, "codex_home", return_value=home),
              patch.object(fixture.subprocess, "Popen", return_value=process) as launch):
            with self.assertRaises(PermissionError):
                fixture.verify_app_server("fixture-codex.exe", home, {"CODEX_HOME": str(home)}, home)
        launch.assert_called_once()
        process.terminate.assert_called_once()
        process.wait.assert_called_once_with(timeout=5)

    def test_rejects_an_unrelated_peer_before_reading_threads(self):
        home = Path.cwd() / "fake-codex-home"
        process = MagicMock(pid=21)
        server = MagicMock()
        with (patch.object(fixture.transport, "daemon_socket", return_value=home / "fixture.sock"),
              patch.object(fixture.subprocess, "Popen", return_value=process),
              patch.object(fixture.codexp.AppServer, "__enter__", return_value=server),
              patch.object(fixture.codexp.AppServer, "__exit__", return_value=False),
              patch.object(fixture.transport.windows_peer, "socket_peer_id", return_value=15)):
            with self.assertRaisesRegex(AssertionError, "Unexpected foreground"):
                fixture.verify_app_server("fixture-codex.exe", home, {"CODEX_HOME": str(home)}, home)
        server.request.assert_not_called()

    def test_escalates_only_the_owned_child_with_bounded_waits(self):
        process = MagicMock()
        process.poll.return_value = None
        process.wait.side_effect = [subprocess.TimeoutExpired("fixture", 5), 1]
        fixture.stop_foreground(process)
        process.terminate.assert_called_once()
        process.kill.assert_called_once()
        self.assertEqual([call.kwargs for call in process.wait.call_args_list], [{"timeout": 5}, {"timeout": 5}])


if __name__ == "__main__":
    unittest.main()
