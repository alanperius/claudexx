"""Verify that ConPTY drafts cannot accidentally submit a history line or modal."""

import unittest
from unittest.mock import patch

import windows_native_console as fixture


class DraftProbe(unittest.TestCase):
    def terminal(self, *chunks):
        console = self.enterContext(patch.object(fixture, "PseudoTerminal")).return_value
        console.read.side_effect = (*chunks, b"", b"")
        return fixture.WindowsTerminal([], None, {}), console

    def test_requires_fresh_full_composer_and_uses_vt_rendering(self):
        statement = "fictional draft"
        terminal, console = self.terminal(
            "› Ask Codex to do anything\x1b[1;1H".encode(),
            "\x1b[2K› fictional \x1b[34m".encode(), b"draft\x1b[0m",
        )
        terminal.prompt(statement)
        self.assertEqual([call.args[0] for call in console.send.call_args_list], [statement.encode(), b"\r"])

    def test_history_and_modal_do_not_authorize_enter(self):
        command = "$to-claude"
        for stale in (f"Previous command: {command}\n› ", f"Confirm {command}?\n› No, exit"):
            with self.subTest(stale=stale):
                terminal, console = self.terminal(stale.encode(), b"")
                with patch.object(fixture.time, "monotonic", side_effect=[0, 0, 17]):
                    with self.assertRaises(fixture.DraftNotDisplayed):
                        terminal.prompt(command)
                console.send.assert_called_once_with(command.encode())

    def test_modal_after_a_verified_draft_still_blocks_enter(self):
        command = "$to-claude"
        for modal in (
            b"\x1b[2J\x1b[HNo, exit",
            b"\x1b[2;1HThis conversation is open in another app\x1b[1;20H",
        ):
            with self.subTest(modal=modal):
                terminal, console = self.terminal(b"", f"› {command}".encode(), modal)
                with self.assertRaises(fixture.DraftNotDisplayed):
                    terminal.prompt(command)
                console.send.assert_called_once_with(command.encode())

    def test_cursor_before_the_end_of_an_indented_draft_does_not_authorize_enter(self):
        command = "$to-claude"
        terminal, console = self.terminal(b"", f"    › {command}\x1b[1;13H".encode())
        with patch.object(fixture.time, "monotonic", side_effect=[0, 0, 17]):
            with self.assertRaises(fixture.DraftNotDisplayed):
                terminal.prompt(command)
        console.send.assert_called_once_with(command.encode())

    def test_return_command_can_span_control_sequences(self):
        terminal, _ = self.terminal(b"", b"claude --resume \x1b[34m", b"fixture-session\x1b[0m")
        terminal.wait_return(b"claude --resume fixture-session", terminal.return_view())
        self.assertNotIn(b"claude --resume fixture-session", terminal.output)

    def test_redraw_does_not_make_an_existing_return_command_fresh(self):
        command = b"claude --resume fixture-session"
        line = b"Previous: " + command
        for update in (b"\x1b]0;Spinner\a", b"\r" + line):
            with self.subTest(update=update):
                terminal, _ = self.terminal(line, update)
                baseline = terminal.return_view()
                with patch.object(fixture.time, "monotonic", side_effect=[0, 0, 17]):
                    with self.assertRaises(fixture.ReturnCommandNotDisplayed):
                        terminal.wait_return(command, baseline)

    def test_return_receipt_can_be_visible_when_raw_bytes_are_fragmented(self):
        for line in (b"Codexp \x1b[34mreturn receipt", b"Codexp return\x1b[2;1Hreceipt"):
            with self.subTest(line=line):
                terminal, _ = self.terminal(line)
                terminal.drain()
                self.assertNotIn(b"Codexp return receipt", terminal.output)
                self.assertTrue(terminal.shows_return_receipt(after=0))


if __name__ == "__main__":
    unittest.main()
