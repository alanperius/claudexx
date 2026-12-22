"""Hosted ARM64 only. Exercise a fresh foreground server and loopback providers."""
import ctypes
import fcntl
import functools
import hashlib
import os
from pathlib import Path
import platform
import pty
import shlex
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import termios
import time
from unittest.mock import patch
from uuid import uuid4
import zipfile

import native_agent_pair as pair
from codexp_cli.transport import daemon_socket

LAB = Path.home().parent
POOL = Path("/private/tmp") / f"codex-daemon-{os.getuid()}"
HEADER = "X-Claudexx-Fixture-Origin"
VARIABLE = "CLAUDEXX_TEST_ORIGIN"
ORIGIN = uuid4().hex
original_environment = pair.native_environment
original_start = pair.start_clis
original_claude_init = pair.ClaudeTerminal.__init__


def require(condition, code):
    if not condition:
        raise AssertionError(code)


def private(folder):
    st = folder.lstat()
    require(folder.resolve(strict=True) == folder and stat.S_ISDIR(st.st_mode)
            and st.st_uid == os.getuid() and stat.S_IMODE(st.st_mode) == 0o700, "directory")
    return st.st_dev, st.st_ino


def empty_pool():
    if not os.path.lexists(POOL):
        return None
    token = private(POOL)
    require(not list(POOL.iterdir()), "unexpected-entries")
    return token


def endpoint(home, proc, expected=None):
    target = daemon_socket(home)
    if target is None:
        return None
    require(target.parent == POOL and proc.poll() is None, "foreign-socket")
    parent = private(POOL)
    st = target.lstat()
    require(st.st_nlink == 1 and list(POOL.iterdir()) == [target], "socket-pool")
    identity = (parent, target, st.st_dev, st.st_ino)
    require(expected is None or identity == expected, "changed-socket")
    return identity


def verify_listener(home, proc, known):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
        stream.settimeout(3)
        stream.connect(str(known[1]))
        uid, gid = ctypes.c_uint(), ctypes.c_uint()
        get = ctypes.CDLL(None).getpeereid
        get.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
        get.restype = ctypes.c_int
        require(get(stream.fileno(), ctypes.byref(uid), ctypes.byref(gid)) == 0
                and uid.value == os.getuid() and stream.getsockopt(0, 2) == proc.pid
                and endpoint(home, proc, known) == known, "foreground-pid")


def cleanup(proc, saved, previous):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    require(proc.poll() is not None, "foreground-reap")
    if saved is not None and os.path.lexists(saved[1]):
        parent, target, device, inode = saved
        st = target.lstat()
        require(private(POOL) == parent and target.parent == POOL and st.st_nlink == 1
                and stat.S_ISSOCK(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o600
                and st.st_uid == os.getuid() and (st.st_dev, st.st_ino) == (device, inode),
                "cleanup-identity")
        target.unlink()
    after = empty_pool()
    if previous is not None:
        require(previous == after, "pool-replaced")
    elif after is not None:
        require(saved is not None and saved[0] == after, "new-pool")
        POOL.rmdir()
    print("Owned foreground process reaped and socket pool checked.", flush=True)


class MarkedProvider(pair.FixtureProvider):
    def do_POST(self):
        self.server.route_markers.append(self.headers.get(HEADER))
        super().do_POST()


def attest_installed_caches(root, env):
    profile = Path(env["CLAUDE_CONFIG_DIR"])
    codex_home = Path(env["CODEX_HOME"])
    require(profile == root / "claude-fixture" and codex_home == root / "codex-state",
            "cache-profile-roots")
    archive_path = Path.home().parent / "package.zip"
    with archive_path.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() ==
                "c7122d1d4d62362385846e55fa2938d058fd364aec9ace6243e8c45bb67294b7",
                "cache-package-checksum")
    cache = Path("plugins/cache")
    with zipfile.ZipFile(archive_path) as archive:
        expected = {entry.filename: entry for entry in archive.infolist()}
        require(len(expected) == len(archive.infolist()) == 32, "cache-package-inventory")
        directories = {parent for name in expected for parent in Path(name).parents}
        for profile_path, marketplace in ((profile, "claudexx-marketplace"), (codex_home, "claudexx-local")):
            package = profile_path / cache / marketplace / "claudexx" / "0.3.0-beta.6"
            require(package.resolve(strict=True) == package, "cache-root")
            files = set()
            for path in package.rglob("*"):
                require(path.resolve(strict=True) == path, "cache-member-link")
                relative = path.relative_to(package)
                mode = path.lstat().st_mode
                if stat.S_ISDIR(mode):
                    require(relative in directories, "cache-directory")
                else:
                    require(stat.S_ISREG(mode), "cache-member-type")
                    files.add(relative.as_posix())
            require(files == set(expected), "cache-member-inventory")
            for name, entry in expected.items():
                path = package / name
                mode = stat.S_IMODE(path.stat().st_mode)
                wanted = stat.S_IMODE(entry.external_attr >> 16)
                require((mode & 0o700) == (wanted & 0o700) and not mode & ~wanted,
                        "cache-member-mode")
                require(path.read_bytes() == archive.read(entry), "cache-member-bytes")
    print("Both native CLI caches match the pinned 32-member Phase 4 package.", flush=True)


def fixture_environment(root, binary, port):
    env, workspace, native = original_environment(root, binary, port)
    interpreter = root / "python3"
    interpreter.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
    interpreter.chmod(0o700)
    for name, shell in {
        "pbcopy": '#!/bin/sh\nexec /bin/cat > "$FIXTURE_CLIPBOARD"\n',
        "pbpaste": '#!/bin/sh\nexec /bin/cat "$FIXTURE_CLIPBOARD"\n',
    }.items():
        helper = root / name
        helper.write_text(shell)
        helper.chmod(0o700)
    endpoint = native / "app-server-control" / "app-server-control.sock"
    assert len(str(endpoint).encode()) < 104
    print("Paired fixture App Server socket path fits Darwin.", flush=True)
    return env, workspace, root / "no-managed-daemon-stop"


def isolated_terminal_init(terminal, binary, thread, cwd, env):
    native = Path(env["CODEX_HOME"])
    assert native.parent.name.startswith("claudexx-pair-")
    assert str(native.parent.parent) == "/private/tmp"
    assert daemon_socket(native) is not None, "Missing verified fixture App Server socket"
    terminal.pid, terminal.fd = pty.fork()
    if terminal.pid == 0:
        os.chdir(cwd)
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 132, 0, 0))
        os.execve(binary, [binary, "--remote", "unix://", "resume", thread, "--no-alt-screen"], env)
    fcntl.ioctl(terminal.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 132, 0, 0))
    terminal.output = bytearray()


def observed_start(claude, binary, root, providers, rounds):
    require(root.name.startswith("claudexx-pair-") and root.parent == Path("/private/tmp")
            and Path(claude) == LAB / "claude/claude" and Path(binary) == LAB / "native/bin/codex"
            and rounds == 2, "launch")
    private(root)
    _, provider = providers
    provider.route_markers = []
    previous = empty_pool()
    owned = saved = None

    def launch(terminal, executable, source, workspace, env):
        nonlocal owned, saved
        require(owned is None and empty_pool() == previous, "pool-before-start")
        home = Path(env["CODEX_HOME"])
        attest_installed_caches(root, env)
        link = home / "app-server-control/app-server-control.sock"
        require(not os.path.lexists(link) and VARIABLE not in env, "unexpected-rendezvous")
        with (home / "config.toml").open("a", encoding="utf-8") as file:
            file.write(f'\n[model_providers.fixture.env_http_headers]\n"{HEADER}" = "{VARIABLE}"\n')
        owned = subprocess.Popen([binary, "app-server", "--listen", "unix://"], cwd=workspace,
                                 env={**env, VARIABLE: ORIGIN}, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            require(owned.poll() is None, "foreground-exit")
            snapshot = endpoint(home, owned)
            if snapshot is not None:
                require(previous is None or previous == snapshot[0], "previous-pool")
                verify_listener(home, owned, snapshot)
                saved = snapshot
                print("Verified foreground listener identity.", flush=True)
                return original_claude_init(terminal, executable, source, workspace, env)
            time.sleep(.05)
        raise TimeoutError("rendezvous")

    try:
        with patch.object(pair.ClaudeTerminal, "__init__", launch):
            original_start(claude, binary, root, providers, rounds)
        require(owned is not None and saved is not None
                and endpoint(root / "codex-state", owned, saved) == saved, "live-origin")
        require(len(provider.route_markers) == len(provider.received) > 0
                and set(provider.route_markers) == {ORIGIN}, "request-origin")
        print("All paired Codex requests carried the foreground origin.", flush=True)
    finally:
        if owned is not None:
            cleanup(owned, saved, previous)


require(os.getuid() == os.geteuid() != 0 and sys.platform == "darwin" and platform.machine() == "arm64"
        and platform.mac_ver()[0].split(".")[0] == "26" and not sys.flags.optimize
        and os.environ.get("CLAUDEXX_HOSTED_PRIVACY") == "1"
        and LAB.parent == Path("/private/tmp") and LAB.name.startswith("cx-redact.")
        and Path.home() == LAB / "home" and tempfile.gettempdir() == "/private/tmp", "host")
private(LAB)
private(Path.home())
require(original_environment.__name__ == "git_workspace", "observer-order")
sys.argv = ["native_agent_pair", "--claude", sys.argv[1], "--rounds", "2"]
with (patch.object(pair, "FixtureProvider", MarkedProvider),
      patch.object(pair, "start_clis", observed_start),
      patch.object(pair.codexp, "AppServer", functools.partial(pair.codexp.AppServer, use_daemon=True)),
      patch.object(pair, "native_environment", fixture_environment),
      patch.object(pair.Terminal, "__init__", isolated_terminal_init)):
    pair.main()
