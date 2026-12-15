"""ConPTY adapters for shared, synthetic native-agent assertions."""

import time

import pyte

from native_console_fixture import ClaudeConsole
from windows_conpty import PseudoTerminal


class WindowsTerminal:
    def __init__(self, arguments, cwd, env):
        self.terminal = PseudoTerminal(arguments, cwd, env)
        self.screen = pyte.Screen(142, 42)
        self.stream = pyte.ByteStream(self.screen)
        self.output = bytearray()

    def drain(self):
        chunk = self.terminal.read()
        if chunk:
            self.output.extend(chunk)
            if len(self.output) > 8 * 1024 * 1024:
                raise AssertionError("The native Windows fixture exceeded its output limit.")
            self.stream.feed(chunk)

    def wait(self, marker, *, after=0, timeout=16):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.drain()
            if marker in self.output[after:]:
                return
        raise AssertionError("The native Windows Codex terminal did not reach a verified state.")

    def send(self, value):
        self.terminal.send(value)

    def prompt(self, text):
        offset = len(self.output)
        self.send(b"\x1b[200~" + text.encode() + b"\x1b[201~")
        self.wait(text.encode(), after=offset)
        self.send(b"\r")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        try:
            if not self.terminal.closed:
                self.send(b"/exit\r")
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline and not self.terminal.closed:
                    self.drain()
        except (OSError, AssertionError):
            pass
        finally:
            self.terminal.close()


class WindowsClaude(ClaudeConsole, WindowsTerminal):
    pass
