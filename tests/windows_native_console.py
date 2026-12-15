"""ConPTY adapters for shared, synthetic native-agent assertions."""

import re
import time

import pyte

from native_console_fixture import ClaudeConsole, ClaudeScreenTimeout
from windows_conpty import PseudoTerminal

MODAL_HEADINGS = (
    "1 hook is new or changed",
    "approve this request",
    "confirm $to-claude",
    "do you trust this",
    "this conversation is open in another app",
    "use session directory",
)
RETURN_MESSAGES = {
    "hook stopped": "hook-stopped",
    "hook failed": "hook-failed",
    "userpromptsubmit": "submit-hook-shown",
    "no claude link is available": "missing-link",
    "no unique claude link": "no-unique-link",
    "its private return state could not be verified": "unverified-return",
    "could not verify the linked codex session": "unverified-thread",
    "preparation timed out": "timeout",
    "linked claude transcript is unavailable": "missing-transcript",
    "no new codex evidence": "empty-return",
    "transfer ready": "return-ui-visible",
}


class DraftNotDisplayed(AssertionError):
    pass


class TurnCompletionNotDisplayed(AssertionError):
    pass


class ReturnCommandNotDisplayed(AssertionError):
    def __init__(self, indicators):
        self.indicators = indicators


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
        raise AssertionError("The native Windows Codex terminal did not reach a verified state.")

    def return_view(self):
        self.drain()
        return "\n".join(self.screen.display)

    def wait_return(self, marker, before, *, timeout=16):
        expected = marker.decode("ascii")
        previous_count = before.count(expected)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.drain()
            display = "\n".join(self.screen.display)
            if display.count(expected) > previous_count:
                return
        visible = "\n".join(self.screen.display).lower()
        raise ReturnCommandNotDisplayed([label for text, label in RETURN_MESSAGES.items() if text in visible])

    def shows_return_receipt(self, *, after):
        notice = "Codexp return receipt"
        display = " ".join(" ".join(self.screen.display).split())
        return notice.encode() in self.output[after:] or notice in display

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
    input_blockers = ("quick safety check", "do you want to use this api key?", "esc to interrupt")
    incremental_command = "/to-codex --no-copy"

    @staticmethod
    def composer_lines(screen):
        return [match[1].rstrip() for line in screen.splitlines()
                if (match := re.fullmatch(r"[ \t]*❯[ \t\u00a0\u202f]*(.*)", line))]

    @classmethod
    def idle(cls, screen):
        return cls.ready(screen) and cls.has_draft(screen, "")

    @classmethod
    def has_draft(cls, screen, text):
        lowered = screen.lower()
        return (cls.composer_lines(screen)[-1:] == [text]
                and not any(blocker in lowered for blocker in cls.input_blockers))

    def submit(self, text):
        self.checking_incremental_draft = text == self.incremental_command
        if not self.checking_incremental_draft:
            return super().submit(text)
        self.wait_screen(self.idle, "ready composer", stable=0.3)
        self.send(text.encode())
        self.wait_screen(lambda view: self.has_draft(view, text), "visible draft")
        if not self.has_draft(self.return_view(), text):
            raise ClaudeScreenTimeout("visible draft")
        self.send(b"\r")
