"""Prove ordinary native resume uses a managed daemon with isolated providers."""

from contextlib import ExitStack, contextmanager
from functools import partial
import hashlib
import json
import os
import platform
from pathlib import Path
import re
import shlex
import socket
import stat
import subprocess
import sys
import tempfile
from threading import Thread
from unittest.mock import patch
from uuid import uuid4
import zipfile

import native_agent_pair as pair
from codexp_cli import codexp, transport
from native_codex import complete_turn, native_environment

HEADER = "X-Claudexx-Fixture-Origin"
VARIABLE = "CLAUDEXX_TEST_ORIGIN"
STDERR_LIMIT = 65_536
CLI_START_SIGNATURES = (
    (b"app server did not become ready on ", "readiness"),
    (b"failed to spawn detached app-server process using ", "spawn"),
    (b"failed to resolve managed Codex binary ", "binary-path"),
    (b"failed to invoke managed Codex binary ", "managed-version-exec"),
    (b"failed to open stderr log for pid-managed app server ", "stderr-open"),
    (b"timed out waiting for daemon operation lock ", "operation-lock"),
    (b"failed to resolve CODEX_HOME", "codex-home"),
)
CHILD_START_SIGNATURES = (
    (b"app-server control socket path exists and is not a socket: ", "socket-collision"),
    (b"app-server control socket is already in use at ", "socket-collision"),
    (b"app-server socket directory ", "socket-setup"),
    (b"socket parent must be ", "socket-setup"),
    (b"socket directory ", "socket-setup"),
    (b"untrusted socket directory", "socket-setup"),
    (b"failed to initialize sqlite state runtime ", "sqlite"),
    (b"error parsing -c overrides: ", "config"),
    (b"error loading default config after config error: ", "config"),
    (b"error loading otel config: ", "config"),
)
NATIVE_STAGES = {"process_spawn", "process_identity", "pid_write", "pid_publish"}
NATIVE_CODES = {1: "eperm", 2: "enoent", 13: "eacces", 22: "einval", 48: "eaddrinuse",
                61: "econnrefused", 63: "enametoolong"}
NATIVE_RESULT_FIELDS = {"timestampMs", "processPid", "stage", "outcome", "elapsedMs", "failure"}
RELEASE = "0.178.0-aarch64-apple-darwin"


class MarkedProvider(pair.FixtureProvider):
    def do_POST(self):
        self.server.route_markers.append(self.headers.get(HEADER))
        super().do_POST()


class FixtureError(RuntimeError):
    """An internal check failed with a fixed, publishable diagnostic code."""


def require(condition, code):
    if not condition:
        raise FixtureError(code)


def set_origin_header(home):
    with (home / "config.toml").open("a", encoding="utf-8") as file:
        file.write(f'\n[model_providers.fixture.env_http_headers]\n"{HEADER}" = "{VARIABLE}"\n')


def stderr_summary(data, *, child=False):
    if len(data) > STDERR_LIMIT:
        return "oversized"
    if not data:
        return "empty"
    if not data.endswith(b"\n"):
        return "incomplete"
    signatures = CHILD_START_SIGNATURES if child else CLI_START_SIGNATURES
    for line in data.splitlines():
        if line.startswith(b"Error: "):
            message = line.removeprefix(b"Error: ")
            for signature, label in signatures:
                if message == signature or (signature.endswith(b" ") and message.startswith(signature)):
                    return label
            if child and re.match(rb"[^:]+/(?:config|requirements)\.toml:\d+:\d+: ", message):
                return "config"
        if child and (line.startswith(b"fatal runtime error: ")
                      or re.match(rb"thread '(codex-main|main)' .* panicked at ", line)):
            return "crash"
    return "unknown"


def cli_cause_chain(data):
    if len(data) > STDERR_LIMIT or not data.endswith(b"\n"):
        return "unavailable", "unavailable", "not-linked"
    if data.count(b"\nCaused by:\n") > 1:
        return "ambiguous", "unavailable", "not-linked"
    _, separator, causes = data.partition(b"\nCaused by:\n")
    if not separator:
        return "absent", "absent", "not-linked"
    stages = []
    errors = []
    current_stage = "unattributed"
    count = 0
    singleton = False
    for line in causes.splitlines():
        if not line.strip():
            break
        if count == 16 or len(line) > 2048:
            return "over-limit", "unavailable", "not-linked"
        match = re.fullmatch(rb"    (?:([0-9]{1,2}): )?(\S.*)", line)
        if not match or singleton:
            return "ambiguous", "unavailable", "not-linked"
        singleton = match[1] is None
        if (singleton and count != 0) or (not singleton and match[1] != str(count).encode("ascii")):
            return "ambiguous", "unavailable", "not-linked"
        detail = match[2]
        stage = next((label for signature, label in CLI_START_SIGNATURES
                      if detail == signature or (signature.endswith(b" ") and detail.startswith(signature))), None)
        if re.fullmatch(rb"failed to record pid-managed app-server process [0-9]+ startup", detail):
            stage = "process-identity"
        elif detail.startswith(b"failed to write pid temp file "):
            stage = "pid-file-write"
        elif detail.startswith(b"failed to publish pid file "):
            stage = "pid-publish"
        if stage:
            stages.append(stage)
            current_stage = stage
        os_error = re.search(rb" \(os error (\d{1,3})\)$", detail)
        if os_error:
            errors.append((os_error[1], current_stage))
        count += 1
    stage_chain = ",".join(stages) or "unrecognized"
    if len(errors) != 1:
        return stage_chain, "multiple" if errors else "absent", "not-linked"
    code, context = errors[0]
    return stage_chain, {
        b"1": "operation-denied",
        b"2": "not-found",
        b"13": "permission-denied",
        b"22": "invalid-argument",
        b"48": "address-in-use",
        b"61": "connection-refused",
        b"63": "name-too-long",
    }.get(code, "unknown"), context


def unique_json_object(fields):
    result = dict(fields)
    if len(result) != len(fields):
        raise ValueError("duplicate diagnostic key")
    return result


def native_start_stages(data, start_pid):
    if not data:
        return "absent"
    if len(data) > STDERR_LIMIT or not data.endswith(b"\n"):
        return "unavailable"
    evidence = {}
    for line in data.splitlines():
        if not line.startswith(b"{"):
            continue
        if len(line) > 2048:
            return "unavailable"
        try:
            record = json.loads(line, object_pairs_hook=unique_json_object)
        except ValueError:
            return "ambiguous"
        stage = record.get("stage")
        if not isinstance(stage, str) or stage not in NATIVE_STAGES:
            continue
        process_pid = record.get("processPid")
        if type(process_pid) is not int or not 1 <= process_pid < 2**32:
            return "ambiguous"
        if process_pid != start_pid:
            continue
        if set(record) != NATIVE_RESULT_FIELDS or stage in evidence:
            return "ambiguous"
        if any(type(record[key]) is not int or not 0 <= record[key] < 2**64
               for key in ("timestampMs", "elapsedMs")):
            return "ambiguous"
        failure = record["failure"]
        if record["outcome"] == "succeeded" and failure is None:
            evidence[stage] = "ok"
        elif record["outcome"] == "failed" and isinstance(failure, dict) and set(failure) == {"kind", "os_code"}:
            code = failure["os_code"]
            if (not isinstance(failure["kind"], str) or len(failure["kind"]) > 64
                    or (code is not None and (type(code) is not int or not -2**31 <= code < 2**31))):
                return "ambiguous"
            evidence[stage] = "failed-" + NATIVE_CODES.get(code, "other")
        else:
            return "ambiguous"
    return ",".join(f"{stage}={result}" for stage, result in evidence.items()) or "absent"


def private_directory(path, *, dir_fd=None):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise PermissionError("fixture directory lacks owner-only permissions")
    except BaseException:
        os.close(fd)
        raise
    return fd


def managed_stderr(directory, filename):
    try:
        fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_uid != os.geteuid() or info.st_mode & 0o077):
                return "invalid"
            with os.fdopen(fd, "rb", closefd=False) as stream:
                return stderr_summary(stream.read(STDERR_LIMIT + 1), child=True)
        finally:
            os.close(fd)
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "unreadable"


def artifact(directory, filename, file_type, present="present"):
    try:
        info = os.stat(filename, dir_fd=directory, follow_symlinks=False)
        return present if file_type(info.st_mode) and info.st_uid == os.geteuid() else "invalid"
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "unreadable"


def package_snapshot(home, home_fd):
    selection = "not-checked"
    try:
        with ExitStack() as stack:
            packages = private_directory("packages", dir_fd=home_fd)
            stack.callback(os.close, packages)
            package = private_directory("app-server-daemon", dir_fd=packages)
            stack.callback(os.close, package)
            selection = artifact(package, "current", stat.S_ISLNK, present="link")
            if selection == "link":
                expected = home / "packages" / "app-server-daemon" / "releases" / RELEASE
                selection = ("expected-link" if os.readlink("current", dir_fd=package) == os.fspath(expected)
                             else "unexpected-link")
            releases = private_directory("releases", dir_fd=package)
            stack.callback(os.close, releases)
            release = artifact(releases, RELEASE, stat.S_ISDIR)
            if release == "present":
                release_fd = private_directory(RELEASE, dir_fd=releases)
                stack.callback(os.close, release_fd)
                if selection == "expected-link":
                    selection = "validated-link"
            return release, selection
    except FileNotFoundError:
        return "absent", selection
    except OSError:
        return "unreadable", selection


def report_start_failure(home, stderr, start_pid):
    stderr.seek(0)
    data = stderr.read(STDERR_LIMIT + 1)
    cli = stderr_summary(data)
    chain, cause, context = cli_cause_chain(data)
    native = native_start_stages(data, start_pid)
    package_root = home / "packages" / "app-server-daemon"
    install_message = b"Installing daemon from CLI version 0.178.0 into " + os.fsencode(package_root) + b"..."
    entries = data.splitlines().count(install_message) if len(data) <= STDERR_LIMIT and data.endswith(b"\n") else -1
    install = {0: "not-observed", 1: "observed"}.get(entries, "inconclusive")
    release, selection, operation = "not-checked", "not-checked", "not-checked"
    try:
        if home.resolve(strict=True) != home:
            raise PermissionError("fixture home is not physical")
        with ExitStack() as stack:
            home_fd = private_directory(home)
            stack.callback(os.close, home_fd)
            release, selection = package_snapshot(home, home_fd)
            directory = private_directory("app-server-daemon", dir_fd=home_fd)
            stack.callback(os.close, directory)
            operation = artifact(directory, "daemon.lock", stat.S_ISREG)
            managed = managed_stderr(directory, "daemon.stderr.log")
            legacy = managed_stderr(directory, "app-server.stderr.log")
            daemon_pid = artifact(directory, "daemon.pid", stat.S_ISREG)
            legacy_pid = artifact(directory, "app-server.pid", stat.S_ISREG)
            try:
                control = private_directory("app-server-control", dir_fd=home_fd)
            except FileNotFoundError:
                rendezvous = "absent"
            except OSError:
                rendezvous = "unreadable"
            else:
                stack.callback(os.close, control)
                rendezvous = artifact(control, transport.CONTROL_SOCKET, stat.S_ISLNK, present="link")
    except OSError:
        managed = legacy = daemon_pid = legacy_pid = rendezvous = "unreadable"
    endpoint = "not-checked"
    if rendezvous == "link":
        try:
            endpoint = "validated" if transport.daemon_socket(home) is not None else "missing"
        except (OSError, RuntimeError, transport.TransferError):
            endpoint = "rejected"
    print(f"Managed start diagnostic: cli={cli} os-error={cause} managed={managed} legacy={legacy} "
          f"daemon-pid={daemon_pid} legacy-pid={legacy_pid} rendezvous={rendezvous} endpoint={endpoint}", flush=True)
    print(f"Managed start causes: stages={chain} os-context={context}", flush=True)
    print(f"Managed native startup: stages={native} install={install} operation-lock={operation} "
          f"release={release} selection={selection}", flush=True)


def command(binary, action, workspace, env):
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        with subprocess.Popen([binary, "app-server", "daemon", action], env=env, cwd=workspace,
                              stdin=subprocess.DEVNULL, stdout=output,
                              stderr=errors if action == "start" else subprocess.DEVNULL) as process:
            try:
                status = process.wait(timeout=35)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
        if action == "start" and status:
            try:
                report_start_failure(Path(env["CODEX_HOME"]), errors, process.pid)
            except Exception:
                # This report must not change the result of the failed start.
                pass
        require(not status, f"daemon-{action}-exit-{status}")
        output.seek(0)
        data = output.read(65_537)
    require(len(data) <= 65_536, f"daemon-{action}-output-too-large")
    return json.loads(data)


@contextmanager
def managed_server(binary, workspace, env, home):
    require(home == Path(env["CODEX_HOME"]), "daemon-home")
    require(transport.daemon_socket(home) is None, "daemon-already-present")
    updater = home / "app-server-daemon/settings.json"
    updater.write_text(json.dumps({"remoteControlEnabled": False, "shutdownGraceSeconds": 1,
                                   "updater": {"autoUpdateEnabled": False}}), encoding="utf-8")
    primary = False
    try:
        boot = command(binary, "start", workspace, env)
        require(boot["status"] == "started", "daemon-start-status")
        print("Managed resume checkpoint: daemon-started", flush=True)
        version = command(binary, "version", workspace, env)
        require(version["status"] == "running" and version["appServerVersion"] == "0.178.0",
                "daemon-version")
        endpoint = transport.daemon_socket(home)
        reported = Path(version["socketPath"]).resolve(strict=True)
        require(endpoint == reported, "daemon-endpoint")
        require(Path(version["managedCodexPath"]).resolve(strict=True).is_relative_to(home),
                "daemon-binary-root")
        print("Managed resume checkpoint: daemon-validated", flush=True)
        yield
    except BaseException:
        primary = True
        raise
    finally:
        try:
            if transport.daemon_socket(home) is not None:
                stopped = command(binary, "stop", workspace, env)
                require(stopped["status"] in {"stopped", "notRunning"}, "daemon-stop-status")
                require(transport.daemon_socket(home) is None, "daemon-stop-endpoint-present")
                print("Managed resume checkpoint: daemon-cleanup-verified", flush=True)
        except (RuntimeError, ValueError, OSError, KeyError, TypeError,
                subprocess.SubprocessError, transport.TransferError) as error:
            if not primary:
                raise
            try:
                print(f"Fixture daemon cleanup unverified ({type(error).__name__}).", flush=True)
            except OSError:
                pass


def prove_embedded_control(binary, provider, marker):
    with tempfile.TemporaryDirectory(prefix="cx-embedded-") as directory:
        root = Path(directory).resolve()
        env, workspace, home = native_environment(root, binary, provider.server_port)
        set_origin_header(home)
        env.update({VARIABLE: marker, "SHELL": "/bin/bash"})
        with codexp.AppServer(binary, workspace, env, use_daemon=False) as server:
            require(server.web_socket is None, "embedded-control-socket")
            result = server.request("thread/start", {"cwd": str(workspace)})
            complete_turn(server, result["thread"]["id"], "Only a synthetic embedded fixture probe.")
    require(len(provider.received) == 1 and provider.route_markers == [marker],
            "embedded-control-marker")
    print("Explicit embedded control confirmed its separate loopback origin.", flush=True)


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


def run(claude, binary, rounds):
    if sys.platform == "darwin":
        home = Path.home()
        fixture_arch = os.environ.get("CLAUDEXX_HOSTED_ARCH")
        require(os.environ.get("CLAUDEXX_HOSTED_MANAGED_FIXTURE") == "1"
                and fixture_arch in {"arm64", "x86_64"} and platform.machine() == fixture_arch and home.name == "home"
                and home.parent.name.startswith("cx-managed.") and home.parent.parent == Path("/private/tmp")
                and tempfile.gettempdir() == "/private/tmp", "hosted-macos-fixture")
    else:
        require(sys.platform == "linux" and os.geteuid() == 1000, "unprivileged-linux-fixture")
        require([name for _, name in socket.if_nameindex()] == ["lo"], "non-loopback-interface")

    embedded_origin, managed_origin = uuid4().hex, uuid4().hex
    original_start = pair.start_clis
    original_claude_init = pair.ClaudeTerminal.__init__
    original_app_server = codexp.AppServer

    def observe(claude_binary, codex_binary, root, providers, count):
        _, provider = providers
        provider.route_markers = []
        print("Managed resume checkpoint: embedded-control", flush=True)
        prove_embedded_control(codex_binary, provider, embedded_origin)
        provider.received.clear()
        provider.route_markers.clear()
        print("Managed resume checkpoint: install-and-cache", flush=True)

        with ExitStack() as stack:
            started = False

            def launch(terminal, executable, source, workspace, env):
                nonlocal started
                if not started:
                    attest_installed_caches(root, env)
                    home = Path(env["CODEX_HOME"])
                    require(home.parent == root and home.name == "codex-state", "paired-fixture-home")
                    if sys.platform == "darwin":
                        executables = {
                            "python3": f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n',
                            "pbcopy": '#!/bin/sh\nexec /bin/cat > "$FIXTURE_CLIPBOARD"\n',
                            "pbpaste": '#!/bin/sh\nexec /bin/cat "$FIXTURE_CLIPBOARD"\n',
                        }
                        for name, script in executables.items():
                            helper = root / name
                            helper.write_text(script)
                            helper.chmod(0o700)
                    set_origin_header(home)
                    # Preserve the already prepared fixture's Python, shims and profile
                    # paths. Only the daemon inherits the managed origin marker.
                    env[VARIABLE] = embedded_origin
                    daemon_env = {**env, VARIABLE: managed_origin}
                    print("Managed resume checkpoint: daemon-setup", flush=True)
                    stack.enter_context(managed_server(codex_binary, workspace, daemon_env, home))
                    started = True
                return original_claude_init(terminal, executable, source, workspace, env)

            with (patch.object(pair.ClaudeTerminal, "__init__", launch),
                  patch.object(pair.codexp, "AppServer", partial(original_app_server, use_daemon=True))):
                original_start(claude_binary, codex_binary, root, providers, count)
            require(started, "managed-fixture-not-started")
            require(len(provider.route_markers) == len(provider.received) > 0
                    and set(provider.route_markers) == {managed_origin},
                    "managed-origin-marker")
            print("Ordinary Codex resume confirmed the managed origin for every paired request.", flush=True)

    sys.argv = ["native_agent_pair", "--claude", claude, "--rounds", str(rounds)]
    require(binary == pair.shutil.which("codex"), "native-codex-launcher")
    with patch.object(pair, "FixtureProvider", MarkedProvider), patch.object(pair, "start_clis", observe):
        pair.main()


if __name__ == "__main__":
    try:
        run(sys.argv[1], sys.argv[2], int(sys.argv[3]))
    except FixtureError as error:
        print(f"Managed resume check failed: {error}", file=sys.stderr)
        raise SystemExit(1) from None
    except (AssertionError, KeyError, OSError, RuntimeError, TypeError, ValueError,
            subprocess.SubprocessError, transport.TransferError) as error:
        print(f"Managed resume diagnostic failed ({type(error).__name__}).", file=sys.stderr)
        raise SystemExit(1) from None
