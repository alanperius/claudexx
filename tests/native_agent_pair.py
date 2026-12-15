"""Opt-in native Claude and Codex CLI round trips with loopback providers.

Run inside a network-isolated Linux fixture with pinned agent binaries and
the pure Python pyte and wcwidth test dependencies on PYTHONPATH.
"""

import argparse
import errno
import fcntl
import json
import os
from pathlib import Path
import pty
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import termios

import pyte

from codexp_cli import codexp
from native_codex import native_environment
from native_console_fixture import ClaudeConsole, assert_request_budget, exercise_rounds, fixture_transcript
from native_codex_plugin import Terminal
from native_fixture_providers import loopback_pair


ROOT = Path(__file__).resolve().parents[1]


class ClaudeTerminal(ClaudeConsole, Terminal):
    def __init__(self, binary, transcript, cwd, env):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(cwd)
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 42, 142, 0, 0))
            os.execve(binary, [binary, "--resume", str(transcript),
                               "--model", "haiku", "--effort", "low", "--tools", ""], env)
        self.screen = pyte.Screen(142, 42)
        self.stream = pyte.ByteStream(self.screen)

    def drain(self):
        if select.select([self.fd], [], [], 0.1)[0]:
            try:
                data = os.read(self.fd, 65536)
            except OSError as exc:
                if exc.errno != errno.EIO:
                    raise
            else:
                self.stream.feed(data)


def start_clis(claude, codex, root, providers, rounds):
    anthropic, openai = providers
    env, workspace, native = native_environment(root, codex, openai.server_port)
    profile = root / "claude-fixture"
    profile.mkdir(mode=0o700)
    env.update(CLAUDE_CONFIG_DIR=str(profile), CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
               DISABLE_AUTOUPDATER="1", CLAUDE_CODE_DISABLE_THINKING="1",
               ANTHROPIC_API_KEY="fixture-not-a-credential",
               ANTHROPIC_BASE_URL=f"http://127.0.0.1:{anthropic.server_port}",
               SHELL="/bin/bash", DISPLAY=":synthetic-fixture")
    (profile / "settings.json").write_text(json.dumps({"syncClaudeAiPlugins": False, "syncClaudeAiSkills": False}))
    (profile / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True, "theme": "dark"}))
    sid, source = fixture_transcript(profile, workspace, "2.1.347")
    if sys.platform == "darwin":
        for command, script in {"pbcopy": 'cat > "$FIXTURE_CLIPBOARD"',
                                "pbpaste": 'cat "$FIXTURE_CLIPBOARD"'}.items():
            clipboard = root / command
            clipboard.write_text(f"#!/bin/sh\n{script}\n")
            clipboard.chmod(0o700)
    else:
        clipboard = root / "xclip"
        clipboard.write_text('#!/bin/sh\n'
                             'test "$1" = -selection && test "$2" = clipboard || exit 1\n'
                             'case "$3" in -in) cat > "$FIXTURE_CLIPBOARD" ;; '
                             '-out) cat "$FIXTURE_CLIPBOARD" ;; *) exit 1 ;; esac\n')
        clipboard.chmod(0o700)
    board = root / "clipboard"
    env.update(FIXTURE_CLIPBOARD=str(board),
               PATH=os.pathsep.join((str(root), str(Path(claude).parent), str(Path(sys.executable).parent), env["PATH"])))
    for binary, action, name in (
        (claude, "install", "claudexx@claudexx-marketplace"),
        (codex, "add", "claudexx@claudexx-local"),
    ):
        for args in (("marketplace", "add", str(ROOT)), (action, name)):
            subprocess.run([binary, "plugin", *args], env=env, cwd=workspace, check=True, capture_output=True, timeout=20)
    try:
        with ClaudeTerminal(claude, source, workspace, env) as claude_terminal:
            claude_terminal.approve_fixture_workspace()
            claude_terminal.submit("/to-codex --no-copy --claude-alias claude")
            claude_terminal.wait_screen(lambda view: "Direction: Claude" in view and "codex resume" in view,
                                        "first transfer")
            binding, = (root / "bridge-state").rglob("binding.json")
            thread = json.loads(binding.read_bytes())["thread_id"]
            assert not openai.received
            with codexp.AppServer(codex, workspace, env) as server:
                server.request("thread/name/set", {"threadId": thread, "name": "Claudexx synthetic fixture"})
            with Terminal(codex, thread, workspace, env) as codex_terminal:
                codex_terminal.wait(b"1 hook is new or changed")
                codex_terminal.wait(b"id=startup/hooks")
                codex_terminal.send(b"\x1b[B\r")
                codex_terminal.wait(b"state=idle:app=codex")
                exercise_rounds(claude_terminal, codex_terminal, anthropic, openai, binding, board.read_bytes, sid, thread, rounds)
    finally:
        if (native / "app-server-control/app-server-control.sock").is_socket():
            subprocess.run([codex, "app-server", "daemon", "stop"], env=env, cwd=workspace,
                           capture_output=True, timeout=15, check=True)
    assert_request_budget(anthropic, openai, rounds)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--claude", required=True, help="Absolute path of the pinned Claude Code binary")
    args = parser.parse_args()
    claude = Path(args.claude).resolve(strict=True)
    codex = shutil.which("codex")
    if not codex or not 1 <= args.rounds <= 10:
        parser.error("Provide the native Codex CLI and one to ten fixture rounds")
    with tempfile.TemporaryDirectory(prefix="claudexx-pair-") as directory, loopback_pair() as providers:
        start_clis(str(claude), codex, Path(directory).resolve(), providers, args.rounds)


if __name__ == "__main__":
    main()
