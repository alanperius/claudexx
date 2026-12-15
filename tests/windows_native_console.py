"""ConPTY adapters for shared, synthetic native-agent assertions."""

import time

import pyte

from native_console_fixture import ClaudeConsole
from windows_conpty import PseudoTerminal

MODAL_HEADINGS = (
    "1 hook is new or changed",
    "approve this request",
    "confirm $to-claude",
    "do you trust this",
    "this conversation is open in another app",
    "use session directory",
)


class DraftNotDisplayed(AssertionError):
    pass


class TurnCompletionNotDisplayed(AssertionError):
    pass


class ReturnCommandNotDisplayed(AssertionError):
    pass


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
        if marker == b"state=done:app=codex":
            raise TurnCompletionNotDisplayed
        if marker.startswith(b"claude --resume "):
            raise ReturnCommandNotDisplayed
        raise AssertionError("The native Windows Codex terminal did not reach a verified state.")

    def send(self, value):
        self.terminal.send(value)

    def composer_contains(self, text):
        cursor = self.screen.cursor
        display = self.screen.display
        line = display[cursor.y].rstrip()
        overlay = any(heading in row.lower() for row in display for heading in MODAL_HEADINGS)
        return not overlay and line.lstrip() == f"› {text}" and cursor.x >= len(line)

    def draft(self, text, _marker):
        # ConPTY can represent the same screen contents with different VT
        # fragments. Verify the complete, newly rendered composer contents.
        self.drain()
        if self.composer_contains(text):
            raise DraftNotDisplayed("The expected draft was already in the composer.")
        self.send(text.encode())
        deadline = time.monotonic() + 16
        while time.monotonic() < deadline:
            offset = len(self.output)
            self.drain()
            if len(self.output) != offset and self.composer_contains(text):
                return
        raise DraftNotDisplayed

    def prompt(self, text):
        self.draft(text, text)
        self.submit_draft(text)

    def submit_draft(self, text):
        self.drain()
        if not self.composer_contains(text):
            raise DraftNotDisplayed("The composer changed before submission.")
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
