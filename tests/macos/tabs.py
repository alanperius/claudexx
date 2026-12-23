"""Fresh Apple Silicon VM only. Synthetic providers. No general pasteboard."""
import ctypes
import fcntl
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
import termios
import time
import tomllib
from uuid import uuid4
import zipfile

import native_agent_pair as pair
from codexp_cli.transport import daemon_socket

import concurrent.futures
import json
import re
import signal
import threading
import uuid
import shutil
from native_agent_pair import SEED, text_blocks, wait_for_armed_receipt
from codexp_cli import bridge, codexp
from codexp_cli.package_files import PLUGIN
from codexp_cli.provenance import CLAUDE_EVIDENCE

LAB = Path.home().parent
POOL = Path("/private/tmp") / f"codex-daemon-{os.getuid()}"
stage = "setup"

SB = ["/usr/bin/sandbox-exec", "-f", str(LAB / "network-and-clipboard.sb")]
CODEX = LAB / "native/bin/codex"
CLAUDE = LAB / "claude/claude"


def mark(value):
    global stage
    stage = value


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


def checkout_version():
    path = pair.ROOT / "plugins/claudexx/codexp_cli/VERSION"
    version = path.read_text().strip()
    require(re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+(?:-[A-Za-z0-9.-]+)?", version), "version")
    return version


def attest_installed_caches(root, env):
    profile = Path(env["CLAUDE_CONFIG_DIR"])
    codex_home = Path(env["CODEX_HOME"])
    require(profile == root / "claude-fixture" and codex_home == root / "codex-state",
            "cache-profile-roots")
    archive_path = Path.home().parent / "package.zip"
    with archive_path.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() ==
                os.environ["CLAUDEXX_ARCHIVE_SHA256"],
                "cache-package-checksum")
    cache = Path("plugins/cache")
    with zipfile.ZipFile(archive_path) as archive:
        expected = {entry.filename: entry for entry in archive.infolist()}
        require(archive.namelist() == [p.as_posix() for p in PLUGIN]
                and len(expected) == len(PLUGIN), "cache-package-inventory")
        directories = {parent for name in expected for parent in Path(name).parents}
        for profile_path, marketplace in ((profile, "claudexx-marketplace"), (codex_home, "claudexx-local")):
            package = profile_path / cache / marketplace / "claudexx" / checkout_version()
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
    print("Both native CLI caches match the checked-out package.", flush=True)


def step(name):
    mark(name)
    print("stage", name, flush=True)


def call(argv, env, cwd, payload=None):
    child = subprocess.run(argv, cwd=cwd, env=env, input=payload, capture_output=True, timeout=40)
    require(child.returncode == 0, "client-exit")
    return child.stdout


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


class Managed:
    def __init__(self, env, cwd):
        self.home = Path(env["CODEX_HOME"])
        self.env, self.cwd = env, cwd
        self.record = self.home / "app-server-daemon/daemon.pid"
        self.pid = None
        self.checked = self.attempted = False
        self.prior_pool = empty_pool()
        self.absent()

    def absent(self):
        for name in ("daemon.pid", "app-server.pid", "daemon-updater.pid", "app-server-updater.pid"):
            try:
                (self.record.parent / name).lstat()
            except FileNotFoundError:
                continue
            raise AssertionError("unexpected record")
        assert daemon_socket(self.home) is None
        pool = empty_pool()
        if self.prior_pool is not None:
            assert pool == self.prior_pool

    def poll(self):
        os.kill(self.pid, 0)
        return None

    def snapshot(self):
        assert self.record.resolve(strict=True) == self.record
        st = self.record.lstat()
        assert stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and st.st_nlink == 1
        assert not st.st_mode & 0o022 and 0 < st.st_size <= 8192
        data = self.record.read_bytes()
        owner = json.loads(data)
        p = owner["pid"]
        assert type(p) is int and p > 1 and p != os.getpid()
        # PROC_PIDUNIQIDENTIFIERINFO, same ABI as the Codex pid backend.
        info = ctypes.create_string_buffer(56)
        n = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidinfo(p, 17, ctypes.c_uint64(1), info, len(info))
        assert n == len(info)
        unique = struct.unpack_from("=Q", info.raw, 16)[0]
        bsd = ctypes.create_string_buffer(136)
        n = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidinfo(p, 3, ctypes.c_uint64(1), bsd, len(bsd))
        assert n == len(bsd)
        flags, status, _, subject, _, uid = struct.unpack_from("=6I", bsd.raw)
        assert subject == p and uid == os.getuid() and status != 5
        n = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidinfo(p, 17, ctypes.c_uint64(1), info, len(info))
        assert n == len(info) and struct.unpack_from("=Q", info.raw, 16)[0] == unique
        sec, usec = struct.unpack_from("=QQ", bsd.raw, 120)
        boot = ctypes.create_string_buffer(37)
        size = ctypes.c_size_t(37)
        assert not ctypes.CDLL(None).sysctlbyname(b"kern.bootsessionuuid", boot, ctypes.byref(size), None, 0)
        assert size.value == 37 and unique and owner["processIdentity"] == {
            "uniqueId": unique, "bootId": boot.value.decode("ascii"),
            "startSeconds": sec, "startMicroseconds": usec,
        }
        return p, st.st_dev, st.st_ino, data

    def identity(self, fresh=False):
        self.checked = False
        owner = self.snapshot()
        if fresh:
            assert self.pid is None
            self.attempted = False
            self.pid = owner[0]
            self.owner = owner
            self.known = endpoint(self.home, self)
        assert owner == self.owner and self.known is not None
        verify_listener(self.home, self, self.known)
        version = json.loads(call([CODEX, "app-server", "daemon", "version"], self.env, self.cwd))
        assert version["status"] == "running" and version["appServerVersion"] == "0.178.0"
        assert Path(version["socketPath"]).resolve(strict=True) == self.known[1]
        managed = Path(version["managedCodexPath"]).resolve(strict=True)
        assert managed.is_relative_to(self.home) and digest(managed) == digest(CODEX)
        raw = ctypes.create_string_buffer(4096)
        size = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidpath(self.pid, raw, len(raw))
        assert 0 < size < len(raw)
        actual = Path(os.fsdecode(raw.value)).resolve(strict=True)
        assert actual in {managed, CODEX} and self.snapshot() == owner
        verify_listener(self.home, self, self.known)
        self.checked = True

    def shutdown(self, interrupt=False):
        assert self.checked and not self.attempted
        self.attempted = True
        self.identity()
        if interrupt:
            # This job owns the fresh home. Never act on a PID alone.
            assert self.snapshot() == self.owner
            os.kill(self.pid, signal.SIGTERM)
        else:
            reply = json.loads(call([CODEX, "app-server", "daemon", "stop"], self.env, self.cwd))
            assert reply["status"] == "stopped"
        end = time.monotonic() + 16
        while True:
            try:
                self.poll()
            except ProcessLookupError:
                break
            assert time.monotonic() < end
            time.sleep(.15)
        self.pid = None
        if not interrupt:
            self.absent()


class FailClosed:
    def __exit__(self, kind, value, tb):
        who = "codex" if isinstance(self, CopiedTerminal) else "claude"
        fd = self.fd
        closed = False
        reaped = False

        def check():
            nonlocal reaped
            if not reaped:
                reaped = os.waitpid(self.pid, os.WNOHANG)[0] == self.pid
            return reaped

        def group():
            assert self.pid > 1 and self.pid not in (os.getpid(), os.getpgrp(), os.getsid(0))
            assert self.pid == os.getpgid(self.pid) == os.getsid(self.pid)

        def close():
            nonlocal closed
            closed = True
            os.close(fd)

        failed = None
        try:
            if kind is None and not check():
                group()
                self.send(b"/exit\r")
                end = time.monotonic() + 4
                while not check() and time.monotonic() < end:
                    self.drain()
            close()
            end = time.monotonic() + 2
            while not check() and time.monotonic() < end:
                time.sleep(.05)
            for sig in (signal.SIGTERM, signal.SIGKILL):
                if check():
                    break
                try:
                    group()
                    if not check():
                        group()
                        os.killpg(self.pid, sig)
                except ProcessLookupError:
                    pass
                end = time.monotonic() + 6
                while not check() and time.monotonic() < end:
                    time.sleep(.05)
            if not check():
                raise TimeoutError
            end = time.monotonic() + 8
            while True:
                try:
                    os.killpg(self.pid, 0)
                except ProcessLookupError:
                    break
                if time.monotonic() >= end:
                    raise TimeoutError
                time.sleep(.1)
            print("reaped", who, flush=True)
        except Exception as error:
            failed = error
            import traceback
            for frame in traceback.extract_tb(error.__traceback__):
                if Path(frame.filename).name == "tabs.py":
                    print("failure-line tabs.py", frame.lineno, flush=True)
            print("cleanup-detail", type(error).__name__ if type(error) in
                  (OSError, PermissionError, ChildProcessError, AssertionError, TimeoutError) else "other")
            print(("cleanup-group-" if reaped else "cleanup-reap-error-") + who, flush=True)
        finally:
            if not closed:
                try:
                    close()
                except Exception as error:
                    failed = failed or error
                    print("cleanup-descriptor-" + who, flush=True)
        if failed is not None and kind is None:
            raise failed
        return False


class SafeClaude(FailClosed, pair.ClaudeTerminal):
    pass


class CopiedTerminal(FailClosed, pair.Terminal):
    def __init__(self, command, cwd, env, embedded):
        # The command goes to the CLI unchanged. No launcher, additional
        # flags, pre-start, configured remote or shell evaluation.
        assert re.fullmatch(rb"codex (?:--no-daemon )?resume [a-f0-9-]{36}", command)
        args = command.decode("ascii").split(" ")
        assert args[0] == "codex" and Path(shutil.which("codex", path=env["PATH"])) == CODEX
        self.pid, self.fd = pty.fork()
        if not self.pid:
            os.chdir(cwd)
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 42, 142, 0, 0))
            if embedded:
                os.execve(SB[0], [*SB, str(CODEX), *args[1:]], env)
            os.execve(CODEX, args, env)
        self.output = bytearray()
        self.display = pair.pyte.Screen(142, 42)
        self.decoder = pair.pyte.ByteStream(self.display)

    def drain(self):
        start = len(self.output)
        super().drain()
        self.decoder.feed(bytes(self.output[start:]))

    def push(self, binding, baseline, previous, providers, counts):
        token = "$claudexx:to-claude"
        prompt = b"Claude already open?"
        start = len(self.output)
        editor = "› " + token + " "
        self.send(b"\x1b[200~" + token.encode() + b" \x1b[201~")
        until = time.monotonic() + 8
        ready = 0
        while time.monotonic() < until:
            self.drain()
            screen = self.display.display
            y, x = self.display.cursor.y, self.display.cursor.x
            line = screen[y]
            aligned = (line[:x].lstrip(" ") == editor and not line[x:].strip(" ")
                       and token.encode() in self.output[start:])
            dialog = any(word in " ".join(screen).lower() for word in
                         ("enter to select", "esc to cancel", "permission required", "confirm selection"))
            if dialog:
                print("push dialog")
                raise AssertionError
            ready = ready + 1 if aligned else 0
            if ready == 2:
                break
        if ready != 2:
            print("push echo-only" if token.encode() in self.output[start:] else "push no-echo")
            if line.strip(" ") == editor.strip():
                print("push cursor")
            if any(row.strip(" ") == editor.strip() for row in screen):
                print("push draft")
            raise AssertionError
        assert tuple(map(len, providers)) == counts
        assert json.loads(binding.read_bytes()) == baseline
        print("push composer")
        submitted = len(self.output)
        self.send(b"\r")
        print("push enter")
        until = time.monotonic() + 20
        while time.monotonic() < until:
            self.drain()
            screen = "\n".join(self.display.display)
            raw = self.output[submitted:]
            data = json.loads(binding.read_bytes())
            receipt = (data.get("return_pending") or {}).get("receipt")
            fresh = bool(receipt and receipt != previous and receipt == data.get("next_prompt_receipt")
                         and receipt == data.get("resume_receipt"))
            quiet = tuple(map(len, providers)) == counts
            seen = prompt in raw or prompt.decode() in screen
            if not quiet:
                break
            if fresh and seen and raw:
                assert b"Codexp return receipt" not in raw and "Codexp return receipt" not in screen
                print("push raw-ok" if prompt in raw else "push rendered-ok")
                return
        print("push receipt" if fresh else "push pending")
        print("push unchanged" if quiet else "push extra-request")
        if seen:
            print("push message")
        for code, text in (("completed", "state=done:app=codex"), ("blocked", "Hook stopped"),
                           ("refused", "Claudexx —"), ("empty", "No new Codex evidence"),
                           ("link", "No unique Claude link"), ("timed", "Preparation timed out"),
                           ("private", "private return state"), ("alias", "No resume alias"),
                           ("execution", "hook failed"), ("edit", "› " + token),
                           ("approval", "approval"), ("ready", "Ready for your next message")):
            if text.encode() in raw or text in screen:
                print("push", code)
        raise AssertionError


    def ready(self, first):
        if first:
            self.wait(b"1 hook is new or changed", timeout=35)
            self.wait(b"id=startup/hooks")
            self.send(b"\x1b[B\r")
        self.wait(b"state=idle:app=codex", timeout=35)


TITLE = (
    "Generate a concise, single-line task title of at most 36 characters and under five words where possible. "
    "Start with an imperative verb. Capitalize only the first word unless the user's language, proper nouns, "
    "acronyms, or code terms require otherwise. Preserve ticket references exactly. Write in the user's language. "
    "Do not use quotes, markdown, or trailing punctuation. Do not answer the request.\n\nUser prompt:\n"
)
TITLE_SCHEMA = {"type": "object", "properties": {"title": {"type": "string", "minLength": 1, "maxLength": 36}},
                "required": ["title"], "additionalProperties": False}


def classify(rows, prompt, evidence, allow_title):
    main, titles = [], []
    for body in rows:
        messages = []
        for index, item in enumerate(body["input"]):
            if item.get("type") == "message":
                content = item["content"]
                text = content if isinstance(content, str) else "".join(part.get("text", "") for part in content)
                messages.append((index, item["role"], text))
        users = [(i, s) for i, r, s in messages if r == "user"]
        output = body.get("text", {}).get("format", {})
        if any(s == TITLE + prompt for _, s in users):
            assert allow_title and output.get("type") == "json_schema" and output.get("schema") == TITLE_SCHEMA
            assert users[-1][1] == TITLE + prompt and json.dumps(body).count(prompt) == 1
            titles.append(body)
            continue
        assert users[-1][1] == prompt and json.dumps(body).count(prompt) == 1
        assert output.get("type") != "json_schema"
        i, = [i for i, r, s in messages if r == "assistant" and s.startswith(CLAUDE_EVIDENCE)
              and s.count(evidence) == 1]
        assert i < users[-1][0] and json.dumps(body).count(evidence) == 1
        main.append(body)
    assert len(titles) <= 1 and len(main) == 1
    return main[0], bool(titles)


def primary(tui, provider, start, prompt, evidence):
    assert start == provider.classified
    end = time.monotonic() + (3 if start == 0 else .30)
    while time.monotonic() < end:
        tui.drain()
    rows = provider.received[start:]
    try:
        body, title = classify(rows, prompt, evidence, start == 0)
    except Exception:
        print("requests extra" if len(rows) > 1 else "requests invalid", flush=True)
        for row in rows[:3]:
            print("requests title-format" if "json_schema" in json.dumps(row.get("text")) else "requests plain-format")
        raise
    provider.classified += len(rows)
    assert len(provider.received) == provider.classified
    print("requests with-title" if title else "requests primary", flush=True)
    return body


class ClaudeObservation(pair.ClaudeProvider):
    def do_POST(self):
        self.server.all_posts.append(True)
        return super().do_POST()


def send_turn(tui, provider, expected):
    prompt = "Continuity-" + uuid4().hex
    start, offset = len(provider.received), len(tui.output)
    tui.send(b"\x1b[200~" + prompt.encode() + b"\x1b[201~")
    end = time.monotonic() + 18
    stable = 0
    while time.monotonic() < end:
        tui.drain()
        rows = tui.display.display
        y, x = tui.display.cursor.y, tui.display.cursor.x
        row = rows[y]
        fresh = prompt.encode() in tui.output[offset:]
        aligned = row[:x].lstrip(" ") == "› " + prompt and not row[x:].strip(" ")
        if any(word in " ".join(rows).lower() for word in
               ("enter to select", "esc to cancel", "permission required", "confirm selection",
                "1 hook is new or changed", "use session directory")):
            print("continuity dialog", flush=True)
            raise AssertionError
        stable = stable + 1 if fresh and aligned else 0
        if stable == 2:
            break
    if stable != 2:
        print("continuity cursor" if fresh else "continuity no-echo", flush=True)
        raise AssertionError
    assert len(provider.received) == start
    print("continuity editor", flush=True)
    offset = len(tui.output)
    tui.send(b"\r")
    tui.wait(b"state=done:app=codex", after=offset)
    body = json.dumps(primary(tui, provider, start, prompt, expected[-1]))
    assert body.count(prompt) == 1
    assert all(body.count(marker) == 1 for marker in expected)
    print("continuity posted", flush=True)
    return prompt


def read(binding, tid):
    state = json.loads(binding.read_bytes())
    assert state["thread_id"] == tid and state["native_permissions"] == ":workspace"
    assert not state.get("restore_permissions") and not state.get("pending_injection")
    return state


def simultaneous(env, root, profile, cwd, main, initial):
    launcher = profile / "plugins/cache/claudexx-marketplace/claudexx" / checkout_version() / "bin/codexp"
    files = []
    for _ in range(10):
        sid = str(uuid4())
        file = main.with_name(sid + ".jsonl")
        seed = "Session-" + uuid4().hex
        rows = [json.loads(row) for row in initial.splitlines()]
        assert rows[0]["message"]["content"] == SEED
        for row in rows:
            row["uuid"] = str(uuid4())
            row["sessionId"] = sid
        rows[0]["message"]["content"] = seed
        rows[1]["parentUuid"] = rows[0]["uuid"]
        file.write_text("".join(json.dumps(row) + "\n" for row in rows))
        files.append((sid, file, seed))
    start, live = threading.Barrier(10, timeout=55), threading.Barrier(10, timeout=55)

    def session(case):
        sid, source, seed = case
        start.wait()
        payload = json.dumps(dict(session_id=sid, transcript_path=str(source), command_args="--no-copy")).encode()
        response = call([*SB, launcher, "_mod-command"], env, launcher.parent.parent, payload)
        info = json.loads(response.splitlines()[-1])
        assert info["copy"] is False
        tid = info["thread_id"]
        binding, = (root / "bridge-state").rglob(sid + "/binding.json")
        read(binding, tid)
        with codexp.AppServer(str(CODEX), cwd, env, use_daemon=True) as server:
            assert server.web_socket is not None
            thread = bridge.read_native_thread(server, tid, codex_home=Path(env["CODEX_HOME"]))
            rollout = Path(thread["path"]).resolve(strict=True)
            assert rollout.is_relative_to(Path(env["CODEX_HOME"]) / "sessions")
            resumed = server.request("thread/resume", {"threadId": tid, "excludeTurns": True})
            assert resumed["thread"]["id"] == tid and codexp.active_permissions(resumed) == ":workspace"
            live.wait()  # All ten independent session subscriptions are open here.
            assert bridge.read_native_thread(server, tid)["id"] == tid
            doc = rollout.read_text()
            assert doc.count(seed) == 1 and all(other not in doc for _, _, other in files if other != seed)
            return tid

    with concurrent.futures.ThreadPoolExecutor(10) as pool:
        ids = list(pool.map(session, files))
    assert len(set(ids)) == 10
    return ids


def exercise_rounds(claude, codex_tui, anthropic, openai, binding, board, sid, thread, rounds, sentinel, current_copy):
    earlier_markers = []
    receipts = set()
    forward = None
    for number in range(1, rounds + 1):
        step("pair-" + str(number))
        marker = f"Codex-cycle-{number}-{uuid.uuid4().hex[:24]}"
        offset = len(codex_tui.output)
        before = len(openai.received)
        codex_tui.send(b"\x1b[200~" + f"Synthetic update: {marker}".encode() + b"\x1b[201~")
        codex_tui.wait(marker.encode(), after=offset)
        codex_tui.send(b"\r")
        deadline = time.monotonic() + 16
        matching = []
        while time.monotonic() < deadline:
            codex_tui.drain()
            matching = [payload for payload in openai.received[before:] if marker in json.dumps(payload)]
            if matching:
                break
        assert matching, "Codex did not send the submitted fixture update"
        codex_tui.wait(b"state=done:app=codex", after=offset)
        request = primary(codex_tui, openai, before, f"Synthetic update: {marker}", forward or SEED)
        forwarded = json.dumps(request)
        assert forwarded.count(forward or SEED) == 1

        counts = len(openai.received), len(anthropic.captured), len(anthropic.all_posts)
        assert counts[0] == openai.classified
        before_transfer = json.loads(binding.read_bytes())
        previous_receipt = (before_transfer.get("return_pending") or {}).get("receipt")
        if number % 2:
            codex_tui.push(binding, before_transfer, previous_receipt, (openai.received, anthropic.captured, anthropic.all_posts), counts)
            assert board() == f"codex resume {thread}".encode()
        else:
            claude.submit("/to-claude")
            claude.wait_screen(lambda view: "Updates ready for your next message" in view, "Pull")
        # These screen checks validate presentation. Only the binding proves freshness.
        terminal = codex_tui if number % 2 else claude
        receipt = wait_for_armed_receipt(binding, previous_receipt, thread, terminal.drain)
        assert counts == (len(openai.received), len(anthropic.captured), len(anthropic.all_posts))

        question = f"Native Claude fixture question {number}. What changed?"
        claude.submit(question)
        claude.wait_screen(lambda view: marker in view and claude.ready(view), "marker recovery")
        request, = [item for item in anthropic.captured[counts[1]:] if question in json.dumps(item)]
        assert sum(text.count(marker) for text in text_blocks(request)) == 1
        assert "return_checkpoint" not in json.loads(binding.read_bytes())

        previous_requests = len(anthropic.captured)
        claude.submit(f"Independent follow up {number}.")
        claude.wait_screen(lambda view: "Mock reply." in view and claude.ready(view), "ordinary follow-up")
        assert len(anthropic.captured) == previous_requests + 1
        assert all(marker not in text for text in text_blocks(anthropic.captured[-1]))
        assert receipt not in receipts
        receipts.add(receipt)
        packet = json.loads((binding.parent / f"{receipt}.return.json").read_bytes())
        assert all(previous in json.dumps(packet["records"]) for previous in earlier_markers)
        earlier_markers.append(marker)

        forward = f"Claude-new-{number}-{uuid.uuid4().hex[:24]}"
        claude.submit(f"New decision: {forward}")
        claude.wait_screen(lambda view: f"Mock independent reply {number}." in view and claude.ready(view),
                           "independent Claude decision")
        delivered = json.loads(binding.read_bytes())["delivered"]
        prior_copy = sentinel()
        claude.submit("/to-codex")
        current_copy(claude, delivered, prior_copy)
    assert len(receipts) == rounds == 10
    return forward


def profile_snapshot(root, env):
    """Check user-selected settings, allowing native hook trust and plugin registrations."""
    profile, home = root / "claude-fixture", root / "codex-state"
    assert Path(env["CLAUDE_CONFIG_DIR"]) == profile and Path(env["CODEX_HOME"]) == home
    assert Path(env["CODEXP_HOME"]) == root / "bridge-state"
    identities = (private(profile), private(home))
    settings = json.loads((profile / "settings.json").read_bytes())
    assert settings["env"]["CLAUDEXX_PROFILE_CANARY"] == "keep"
    assert settings["syncClaudeAiPlugins"] is False and settings["syncClaudeAiSkills"] is False
    config = tomllib.loads((home / "config.toml").read_text())
    assert config["default_permissions"] == ":workspace"
    assert config["approval_policy"] == "on-request"
    assert config["cli_auth_credentials_store"] == "file"
    assert config["model_provider"] == "fixture"
    assert not os.path.lexists(home / "auth.json")
    return identities, config["model_providers"]["fixture"]["base_url"]


def install(root, anthropic, openai, embedded):
    env, workspace, home = pair.native_environment(root, str(CODEX), openai.server_port)
    profile = root / "claude-fixture"
    profile.mkdir(mode=0o700)
    env.update(CLAUDE_CONFIG_DIR=str(profile), CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
               DISABLE_AUTOUPDATER="1", CLAUDE_CODE_DISABLE_THINKING="1",
               ANTHROPIC_API_KEY="fixture-not-a-credential", SHELL="/bin/bash",
               ANTHROPIC_BASE_URL=f"http://127.0.0.1:{anthropic.server_port}",
               CX_PASTEBOARD="org.claudexx.fixture." + uuid4().hex,
               HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
               ALL_PROXY="http://127.0.0.1:1", NO_PROXY="127.0.0.1,localhost",
               LC_CTYPE="en_US.UTF-8", PATH=str(root)+":"+env["PATH"])
    (profile / "settings.json").write_text(json.dumps({
        "env": {"CLAUDEXX_PROFILE_CANARY": "keep"},
        "syncClaudeAiPlugins": False, "syncClaudeAiSkills": False,
    }))
    (profile / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True, "theme": "dark"}))
    config = home / "config.toml"
    config.write_text("check_for_update_on_startup = false\n" + config.read_text())
    (home / "app-server-daemon/settings.json").write_text(json.dumps({
        "remoteControlEnabled": False, "shutdownGraceSeconds": 1, "updater": {"autoUpdateEnabled": False}}))
    for name in ("pbcopy", "pbpaste"):
        shutil.copyfile(LAB / "board", root / name)
        (root / name).chmod(0o700)
    for name, argv in (("python3", [sys.executable]), ("claude", [*SB, str(CLAUDE)])):
        file = root / name
        file.write_text('#!/bin/sh\nexec ' + shlex.join(argv) + ' "$@"\n')
        file.chmod(0o700)
    assert not (home / "auth.json").exists()
    assert not (profile / "plugins").exists() and not (home / "plugins").exists()
    original = profile_snapshot(root, env)
    manager = Managed(env, workspace)
    for binary, action, name in (
        (CLAUDE, "install", "claudexx@claudexx-marketplace"),
        (CODEX, "add", "claudexx@claudexx-local"),
    ):
        for args in (("marketplace", "add", str(pair.ROOT)), (action, name)):
            call([*SB, binary, "plugin", *args], env, workspace)
    attest_installed_caches(root, env)
    assert profile_snapshot(root, env) == original
    manager.absent()
    sid, source = pair.fixture_transcript(profile, workspace, "2.1.347")
    return manager, profile, sid, source, original


def flow(root, anthropic, openai, embedded):
    step("embedded-install" if embedded else "cold-install")
    manager, profile, sid, source, original = install(root, anthropic, openai, embedded)
    cwd, env = manager.cwd, manager.env
    initial = source.read_text()
    def board():
        return call([*SB, root / "pbpaste", "-Prefer", "txt"], env, cwd)
    def sentinel():
        value = ("sentinel-" + uuid4().hex).encode()
        call([*SB, root / "pbcopy"], env, cwd, value)
        assert board() == value
        return value

    def current_copy(c, before, sentinel_value):
        def complete(view):
            # This confirms visible guidance only. The sentinel and delivery
            # change establish a fresh copy even if a prior block is visible.
            notice = view.rsplit("Clipboard:", 1)
            return (len(notice) == 2 and notice[1].lstrip().startswith("Copied")
                    and "Transfer: Incremental" in notice[1] and c.ready(view)
                    and json.loads(binding.read_bytes()).get("delivered") != before)
        c.wait_screen(complete, "incremental copy", timeout=30, stable=.20)
        end = time.monotonic() + 5
        reader = None
        while (remaining := end - time.monotonic()) > 0:
            reader = subprocess.run([*SB, root / "pbpaste", "-Prefer", "txt"], env=env,
                                    cwd=cwd, capture_output=True, timeout=min(remaining, 3))
            if time.monotonic() >= end:
                raise TimeoutError
            if reader.returncode == 0:
                if reader.stdout == command:
                    assert read(binding, tid)["delivered"] != before
                    if time.monotonic() >= end:
                        raise TimeoutError
                    print("clipboard refreshed", flush=True)
                    return
                if reader.stdout != sentinel_value:
                    print("clipboard different", flush=True)
                    raise AssertionError
            elif reader.returncode != 6 or reader.stdout:
                print("clipboard reader-error", flush=True)
                raise AssertionError
            time.sleep(min(.1, max(0, end - time.monotonic())))
        if reader is None:
            raise TimeoutError
        print("clipboard no-text" if reader.returncode == 6 else "clipboard stale", flush=True)
        raise TimeoutError

    def launch():
        manager.absent()
        copied = board()
        assert copied == command
        return CopiedTerminal(copied, cwd, env, embedded)
    def new_claude():
        return SafeClaude(str(root / "claude"), source, cwd, env)
    action = "/to-codex" + (" --no-daemon" if embedded else "")
    prefix = "codex" + (" --no-daemon" if embedded else "") + " resume "
    try:
        step("named-board")
        sentinel()
        with new_claude() as c:
            step("review-workspace")
            c.approve_fixture_workspace()
            manager.absent()
            step("first-transfer")
            c.submit(action)
            c.wait_screen(lambda v: "Direction: Claude" in v and "Clipboard: Copied" in v
                          and "Context: Maximum" in v and prefix in v, "first", timeout=40)
            binding, = (root / "bridge-state").rglob("binding.json")
            tid = json.loads(binding.read_bytes())["thread_id"]
            assert str(uuid.UUID(tid)) == tid and tid != sid and binding.parent.name == sid
            command = (prefix + tid).encode()
            assert command.decode() in "\n".join(c.screen.display) and board() == command
            assert not openai.received
            state = read(binding, tid)
            assert not state.get("return_pending")
            step("copied-recovery" if embedded else "copied-plain")
            with launch() as tui:
                step("hook-review")
                tui.ready(True)
                if embedded:
                    manager.absent()
                    step("embedded-first")
                    first = send_turn(tui, openai, [SEED])
                else:
                    manager.identity(fresh=True)
                    step("automatic-start")
                    step("paired")
                    last = exercise_rounds(c, tui, anthropic, openai, binding, board, sid, tid, 10, sentinel, current_copy)
                    assert board() == command
                    manager.identity()
                    step("ten-pairs")
            if embedded:
                step("embedded-increment")
                prior = read(binding, tid)["delivered"]
                last = "Claude-new-1-" + uuid4().hex[:24]
                c.submit("New decision: " + last)
                c.wait_screen(lambda v: "Mock independent reply" in v and c.ready(v), "new decision")
                prior_copy = sentinel()
                c.submit(action)
                current_copy(c, prior, prior_copy)
                with launch() as tui:
                    tui.ready(False)
                    send_turn(tui, openai, [first, last])
                manager.absent()
                assert profile_snapshot(root, env) == original
                step("embedded-reopened")
                return
            step("concurrent")
            assert tid not in simultaneous(env, root, profile, cwd, source, initial)
            step("ten-live")
        before = read(binding, tid)
        old = manager.pid
        step("interrupt")
        manager.shutdown(interrupt=True)
        step("interrupted")
        with new_claude() as c:
            c.wait_screen(c.ready, "reopened source")
            assert board() == command and read(binding, tid) == before
            copied = board()
            assert copied == command
            with CopiedTerminal(copied, cwd, env, False) as tui:
                step("resume-after-failure")
                tui.ready(False)
                manager.identity(fresh=True)
                assert manager.pid != old
                step("replacement-verified")
                fresh = send_turn(tui, openai, [SEED, last])
                previous = before["return_pending"]["receipt"]
                c.submit("/to-claude")
                c.wait_screen(lambda v: "Updates ready for your next message" in v, "reopen pull")
                rid = wait_for_armed_receipt(binding, previous, tid, c.drain)
                packet = json.loads((binding.parent / f"{rid}.return.json").read_bytes())
                records = json.dumps(packet["records"])
                assert fresh in records and "Codex-cycle-1-" in records and "Codex-cycle-10-" in records
                state = read(binding, tid)
                assert state["delivered"] == before["delivered"]
                step("reopened-history-and-pull")
        manager.shutdown()
        assert profile_snapshot(root, env) == original
        step("profiles-preserved")
        step("stopped-and-absent")
    finally:
        primary = sys.exc_info()[1]
        cleanup = None
        if manager.pid is not None and manager.checked and not manager.attempted:
            try:
                manager.shutdown()
            except Exception as error:
                cleanup = error
                import traceback
                print("cleanup-daemon", flush=True)
                for frame in traceback.extract_tb(error.__traceback__):
                    if Path(frame.filename).name == "tabs.py":
                        print("failure-line tabs.py", frame.lineno, flush=True)
        try:
            call([*SB, LAB / "board", "release"], env, cwd)
        except Exception as error:
            print("cleanup-board", flush=True)
            cleanup = cleanup or error
        if cleanup is not None:
            print("cleanup-incomplete", flush=True)
            if primary is None:
                raise cleanup


def main():
    require(__debug__ and os.environ.get("CLAUDEXX_HOSTED_RUNNER") == "github-hosted", "hosted-only")
    assert platform.system() == "Darwin" and platform.machine() == "arm64" and os.geteuid()
    assert os.environ["CLAUDEXX_HOSTED_PRIVACY"] == "1"
    assert re.fullmatch(r"/private/tmp/cx-tabs\.[a-zA-Z0-9]{8}", str(LAB))
    private(LAB)
    assert LAB / "product" == pair.ROOT
    os.umask(0o077)
    for name in ("ordinary", "recovery"):
        root = LAB / name
        root.mkdir(mode=0o700)
        with (pair.ThreadingHTTPServer(("127.0.0.1", 0), ClaudeObservation) as anthropic,
              pair.ThreadingHTTPServer(("127.0.0.1", 0), pair.FixtureProvider) as openai):
            anthropic.captured, anthropic.all_posts = [], []
            openai.received, openai.classified = [], 0
            for server in (anthropic, openai):
                threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                flow(root, anthropic, openai, name == "recovery")
            finally:
                anthropic.shutdown()
                openai.shutdown()
        assert len(openai.received) == openai.classified
        empty_pool()
        step(name + "-complete")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        import traceback
        for f in traceback.extract_tb(error.__traceback__):
            if Path(f.filename).name in ("tabs.py","native_agent_pair.py","native_codex_plugin.py"):
                print("failure-line", Path(f.filename).name, f.lineno, flush=True)
        raise SystemExit(1)
