"""Hosted ARM64 only. Exercise a fresh foreground server and loopback providers."""
from contextlib import contextmanager, ExitStack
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
stage = "setup"


def mark(value):
    global stage
    stage = value


def report(kind):
    try:
        print(f"Diagnostic {kind} {stage}", flush=True)
    except Exception:
        pass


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


def fingerprint(st, lock):
    require((stat.S_ISREG(st.st_mode) and st.st_size == 0) if lock else stat.S_ISSOCK(st.st_mode),
            "entry-type")
    require(st.st_uid == os.getuid() and stat.S_IMODE(st.st_mode) == 0o600
            and st.st_nlink == 1, "entry-metadata")
    return st.st_dev, st.st_ino


def endpoint(home, proc, expected=None):
    mark("resolve")
    target = daemon_socket(home)
    if target is None:
        return None
    mark("target")
    require(target.parent == POOL and proc.poll() is None, "foreign-socket")
    mark("pool")
    parent = private(POOL)
    # Codex 0.178.0 keeps the startup lock file after unlocking it.
    # See bind_private_daemon_socket in app-server-transport/transport/unix_socket.rs.
    lock = target.with_suffix(".lock")
    mark("inventory")
    require(set(POOL.iterdir()) == {target, lock}, "socket-pool")
    mark("socket")
    socket_id = fingerprint(target.lstat(), False)
    mark("lock")
    lock_id = fingerprint(lock.lstat(), True)
    identity = (parent, target, socket_id, lock_id)
    mark("recheck")
    require(private(POOL) == parent and socket_id != lock_id, "pool-identity")
    require(expected is None or identity == expected, "changed-socket")
    return identity


def verify_listener(home, proc, known):
    mark("connect")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
        stream.settimeout(3)
        stream.connect(str(known[1]))
        mark("peer-uid")
        uid, gid = ctypes.c_uint(), ctypes.c_uint()
        get = ctypes.CDLL(None).getpeereid
        get.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
        get.restype = ctypes.c_int
        require(get(stream.fileno(), ctypes.byref(uid), ctypes.byref(gid)) == 0
                and uid.value == os.getuid(), "foreground-uid")
        mark("peer-pid")
        require(stream.getsockopt(0, 2) == proc.pid, "foreground-pid")
        require(endpoint(home, proc, known) == known, "foreground-recheck")


def clear_residuals(saved):
    parent, target, socket_id, lock_id = saved
    require(target.parent == POOL and private(POOL) == parent, "cleanup-parent")
    directory = os.open(POOL, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        entry = target.name
        lock = target.with_suffix(".lock").name
        ids = {entry: socket_id, lock: lock_id}

        def verify(remaining):
            st = os.fstat(directory)
            require((st.st_dev, st.st_ino) == parent == private(POOL), "cleanup-directory")
            require(set(os.listdir(directory)) == remaining <= ids.keys(), "cleanup-inventory")
            for name in remaining:
                info = os.stat(name, dir_fd=directory, follow_symlinks=False)
                require(fingerprint(info, name == lock) == ids[name], "cleanup-identity")

        pending = set(os.listdir(directory))
        verify(pending)
        handle = None
        try:
            if lock in pending:
                mark("residual-lock")
                handle = os.open(lock, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                require(fingerprint(os.fstat(handle), True) == lock_id, "residual-lock")
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            mark("residual-verify")
            verify(pending)
            for name in (entry, lock):
                if name in pending:
                    mark("residual-socket" if name == entry else "residual-unlock")
                    verify(pending)
                    os.unlink(name, dir_fd=directory)
                    pending.remove(name)
            verify(set())
        finally:
            if handle is not None:
                os.close(handle)
    finally:
        os.close(directory)


def cleanup(proc, saved, previous):
    mark("reap")
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    require(proc.poll() is not None, "foreground-reap")
    print("Owned foreground child reaped.", flush=True)
    mark("residual-pool")
    if saved is not None and os.path.lexists(POOL):
        clear_residuals(saved)
    mark("pool-final")
    after = empty_pool()
    if previous is not None:
        require(previous == after, "pool-replaced")
    elif after is not None:
        require(saved is not None and saved[0] == after, "new-pool")
        require(private(POOL) == after, "pool-changed")
        POOL.rmdir()
        require(not os.path.lexists(POOL), "pool-removal")
    print("Owned foreground process reaped and socket pool checked.", flush=True)


def finish(owned, saved, previous, primary):
    if owned is None:
        mark("no-child")
        report("cleanup")
        return
    try:
        cleanup(owned, saved, previous)
    except BaseException:
        report("cleanup")
        if primary is None:
            raise


class MarkedProvider(pair.FixtureProvider):
    def do_POST(self):
        values = self.headers.get_all(HEADER, [])
        self.server.route_markers.append(values[0] if len(values) == 1 else None)
        super().do_POST()


def attest_installed_caches(root, env):
    profile = Path(env["CLAUDE_CONFIG_DIR"])
    codex_home = Path(env["CODEX_HOME"])
    require(profile == root / "claude-fixture" and codex_home == root / "codex-state",
            "cache-profile-roots")
    archive_path = Path.home().parent / "package.zip"
    with archive_path.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() ==
                "d1e457d8ce7031c43dd43f377927ad993ef850aa55b6c8895a4d9bae7c798cc4",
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
    trace = root / "hook-observation"
    trace.mkdir(mode=0o700)
    script = Path(__file__).with_name("observe_hook.py").resolve(strict=True)
    command = shlex.join([sys.executable, "-IB", str(script), str(root), str(LAB)])
    interpreter.write_text('#!/bin/sh\nexec ' + command + ' "$@"\n')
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
    assert native.parent.name.startswith(("claudexx-pair-", "cx-active-"))
    assert str(native.parent.parent) == "/private/tmp"
    assert daemon_socket(native) is not None, "Missing verified fixture App Server socket"
    terminal.pid, terminal.fd = pty.fork()
    if terminal.pid == 0:
        os.chdir(cwd)
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 132, 0, 0))
        os.execve(binary, [binary, "--remote", "unix://", "resume", thread, "--no-alt-screen"], env)
    fcntl.ioctl(terminal.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 132, 0, 0))
    terminal.output = bytearray()


def hosted():
    require(os.getuid() == os.geteuid() != 0 and sys.platform == "darwin" and platform.machine() == "arm64"
            and platform.mac_ver()[0].split(".")[0] == os.environ["FIXTURE_MAC_MAJOR"]
            and not sys.flags.optimize and os.environ.get("CLAUDEXX_HOSTED_PRIVACY") == "1"
            and LAB.parent == Path("/private/tmp") and LAB.name.startswith("cx-redact.")
            and Path.home() == LAB / "home" and tempfile.gettempdir() == "/private/tmp"
            and Path.cwd() == LAB / "product" and pair.ROOT == LAB / "product", "host")
    private(LAB)
    private(Path.home())


@contextmanager
def listener(binary, workspace, env):
    hosted()
    root = workspace.parent
    home = Path(env["CODEX_HOME"])
    require(root.name.startswith(("claudexx-pair-", "cx-active-")) and root.parent == Path("/private/tmp")
            and Path(binary) == LAB / "native/bin/codex" and home == root / "codex-state"
            and workspace == root / "workspace with spaces", "launch")
    private(root)
    private(home)
    previous = empty_pool()
    owned = saved = None
    try:
        mark("existing-link")
        link = home / "app-server-control/app-server-control.sock"
        require(not os.path.lexists(link), "unexpected-rendezvous")
        mark("existing-variable")
        require(VARIABLE not in env and ORIGIN not in env.values(), "unexpected-variable")
        mark("config")
        config = home / "config.toml"
        require(HEADER not in config.read_text(), "duplicate-header")
        with config.open("a", encoding="utf-8") as file:
            file.write(f'\n[model_providers.fixture.env_http_headers]\n"{HEADER}" = "{VARIABLE}"\n')
        mark("launch")
        owned = subprocess.Popen([binary, "app-server", "--listen", "unix://"], cwd=workspace,
                                 env={**env, VARIABLE: ORIGIN}, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            mark("poll")
            require(owned.poll() is None, "foreground-exit")
            snapshot = endpoint(home, owned)
            if snapshot is not None:
                require(previous is None or previous == snapshot[0], "previous-pool")
                verify_listener(home, owned, snapshot)
                saved = snapshot
                print("Verified foreground listener identity.", flush=True)
                def check():
                    verify_listener(home, owned, saved)
                    return owned.pid
                mark("scenario")
                yield check
                require(check() == owned.pid, "listener-changed")
                return
            time.sleep(.05)
        mark("timeout")
        raise TimeoutError("rendezvous")
    except BaseException:
        report("failure")
        raise
    finally:
        finish(owned, saved, previous, sys.exc_info()[1])


def run_pair():
    hosted()
    original_init = pair.ClaudeTerminal.__init__

    def observe(claude, binary, root, providers, rounds):
        provider = providers[1]
        provider.route_markers = []
        checks = []
        require(Path(claude) == LAB / "claude/claude" and rounds == 1, "input")
        with ExitStack() as stack:
            def launch(terminal, executable, source, workspace, env):
                require(not checks, "second-launch")
                attest_installed_caches(root, env)
                checks.append(stack.enter_context(listener(binary, workspace, env)))
                return original_init(terminal, executable, source, workspace, env)
            with patch.object(pair.ClaudeTerminal, "__init__", launch):
                original_start(claude, binary, root, providers, rounds)
            check, = checks
            require(check() > 1, "origin-peer")
            require(len(provider.received) == 1 and provider.route_markers == [ORIGIN], "origin")
            print("One foreground Codex request verified.", flush=True)

    sys.argv = ["native_agent_pair", "--claude", str(LAB / "claude/claude"), "--rounds", "1"]
    with (patch.object(pair, "FixtureProvider", MarkedProvider),
          patch.object(pair, "start_clis", observe),
          patch.object(pair.codexp, "AppServer", functools.partial(pair.codexp.AppServer, use_daemon=True)),
          patch.object(pair, "native_environment", fixture_environment),
          patch.object(pair.Terminal, "__init__", isolated_terminal_init)):
        pair.main()
    print("Foreground retry complete.", flush=True)
