"""Prove ordinary native resume uses a managed daemon with isolated providers."""

from contextlib import ExitStack, contextmanager
from functools import partial
import errno
import json
import os
from pathlib import Path
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

import native_agent_pair as pair
from codexp_cli import codexp, transport
from native_codex import complete_turn, native_environment

HEADER = "X-Claudexx-Fixture-Origin"
VARIABLE = "CLAUDEXX_TEST_ORIGIN"


class MarkedProvider(pair.FixtureProvider):
    def do_POST(self):
        self.server.route_markers.append(self.headers.get(HEADER))
        super().do_POST()


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def set_origin_header(home):
    with (home / "config.toml").open("a", encoding="utf-8") as file:
        file.write(f'\n[model_providers.fixture.env_http_headers]\n"{HEADER}" = "{VARIABLE}"\n')


def command(binary, action, workspace, env):
    with tempfile.TemporaryFile() as output:
        result = subprocess.run([binary, "app-server", "daemon", action], env=env, cwd=workspace,
                                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL, timeout=35)
        require(not result.returncode, f"The owned daemon {action} failed (exit {result.returncode}).")
        output.seek(0)
        data = output.read(65_537)
    require(len(data) <= 65_536, "The fixture received an oversized daemon result.")
    return json.loads(data)


@contextmanager
def managed_server(binary, workspace, env, home):
    require(home == Path(env["CODEX_HOME"]), "Unexpected daemon fixture home.")
    require(transport.daemon_socket(home) is None, "A daemon already occupies the fixture home.")
    updater = home / "app-server-daemon/settings.json"
    updater.write_text(json.dumps({"remoteControlEnabled": False, "shutdownGraceSeconds": 1,
                                   "updater": {"autoUpdateEnabled": False}}), encoding="utf-8")
    primary = False
    try:
        boot = command(binary, "start", workspace, env)
        require(boot["status"] == "started", "The fixture daemon did not start.")
        version = command(binary, "version", workspace, env)
        require(version["status"] == "running" and version["appServerVersion"] == "0.178.0",
                "The managed server did not confirm the pinned version.")
        endpoint = transport.daemon_socket(home)
        reported = Path(version["socketPath"]).resolve(strict=True)
        require(endpoint == reported, "The daemon and the client selected different endpoints.")
        require(Path(version["managedCodexPath"]).resolve(strict=True).is_relative_to(home),
                "The selected daemon binary is outside the fixture home.")
        yield
    except BaseException:
        primary = True
        raise
    finally:
        try:
            if transport.daemon_socket(home) is not None:
                stopped = command(binary, "stop", workspace, env)
                require(stopped["status"] in {"stopped", "notRunning"}, "Fixture daemon stop was not confirmed.")
                require(transport.daemon_socket(home) is None, "Fixture daemon still accessible after stop.")
        except (RuntimeError, ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
            if not primary:
                raise
            print(f"Fixture daemon cleanup unverified ({type(error).__name__}).", flush=True)


def prove_embedded_control(binary, provider, marker):
    with tempfile.TemporaryDirectory(prefix="cx-embedded-") as directory:
        root = Path(directory).resolve()
        env, workspace, home = native_environment(root, binary, provider.server_port)
        set_origin_header(home)
        env.update({VARIABLE: marker, "SHELL": "/bin/bash"})
        with codexp.AppServer(binary, workspace, env, use_daemon=False) as server:
            require(server.web_socket is None, "The explicit embedded control used a managed socket.")
            result = server.request("thread/start", {"cwd": str(workspace)})
            complete_turn(server, result["thread"]["id"], "Only a synthetic embedded fixture probe.")
    require(len(provider.received) == 1 and provider.route_markers == [marker],
            "The embedded positive control did not expose its distinct process marker.")
    print("Explicit embedded control confirmed its separate loopback origin.", flush=True)


def install_interpreter(root):
    trace = root / "hook-observation"
    trace.mkdir(mode=0o700)
    interpreter = root / "python3"
    observer = Path(__file__).with_name("observe_hook.py")
    interpreter.write_text('#!/bin/sh\n'
                           f'exec /usr/bin/python3 -IB {shlex.quote(str(observer))} {shlex.quote(str(root))} "$@"\n')
    interpreter.chmod(0o700)
    return interpreter, trace


def prove_route(binary, port):
    with tempfile.TemporaryDirectory(prefix="claudexx-pair-preflight-", dir="/fixture") as tmp:
        root = Path(tmp).resolve()
        env, workspace, _ = native_environment(root, binary, port)
        interpreter, trace = install_interpreter(root)
        profile = root / "claude-fixture"
        profile.mkdir(mode=0o700)
        cache = profile / "plugins/cache/claudexx-marketplace/claudexx/0.3.0-beta.6"
        cache.parent.mkdir(parents=True, mode=0o700)
        shutil.copytree(pair.ROOT / "plugins" / "claudexx", cache)
        env.update(CLAUDE_CONFIG_DIR=str(profile), PATH=str(root) + ":" + env["PATH"])
        found = subprocess.run(["/bin/sh", "-c", "command -v python3"], env=env, cwd=workspace,
                               capture_output=True, check=True, timeout=5)
        assert found.stdout.decode().strip() == str(interpreter)
        source = cache / "bin" / "codexp.py"
        ran = subprocess.run(["python3", "-I", "-B", str(source), "_plugin-return-hook"],
                             input=b'{"hook_event_name":"FixtureRouteProbe"}', env=env, cwd=workspace,
                             capture_output=True, timeout=5)
        assert ran.returncode == 0 and not ran.stdout and not ran.stderr
        records = [json.loads(file.read_bytes()) for file in trace.glob("route-*.json")]
        assert len(records) == 2 and {"entry", "forwarded"} == {item["stage"] for item in records}
        assert all(item["guard"] == "accepted-cache" for item in records)
        forwarded = next(item for item in records if item["stage"] == "forwarded")
        assert forwarded["status"] == 0 and forwarded["event"] == "FixtureRouteProbe" and not forwarded["observed"]
        print('{"route_preflight":"passed","command_resolution":"fixture"}', flush=True)


def verify_network():
    require([name for _, name in socket.if_nameindex()] == ["lo"], "Expected loopback only.")
    with socket.socket() as connection:
        connection.settimeout(1)
        try:
            connection.connect(("192.0.2.1", 9))
        except OSError as error:
            require(error.errno in {errno.ENETUNREACH, errno.EHOSTUNREACH}, "Unexpected route probe result.")
        else:
            raise RuntimeError("The fixture could reach an external address.")
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        with socket.create_connection(server.getsockname(), timeout=1) as client:
            with server.accept()[0] as peer:
                client.sendall(b"fixture")
                require(peer.recv(7) == b"fixture", "The fixture cannot use loopback.")
    print('{"network_preflight":"loopback-only"}', flush=True)


def attest_installed_caches(root, env):
    from observe_hook import matches_release

    profile = Path(env["CLAUDE_CONFIG_DIR"])
    codex_home = Path(env["CODEX_HOME"])
    require(profile == root / "claude-fixture" and codex_home == root / "codex-state",
            "Unexpected installed profile roots.")
    cache = Path("plugins/cache")
    claude = profile / cache / "claudexx-marketplace" / "claudexx" / "0.3.0-beta.6"
    codex = codex_home / cache / "claudexx-local" / "claudexx" / "0.3.0-beta.6"
    for vendor_cache in (claude, codex):
        require(vendor_cache.resolve(strict=True) == vendor_cache and matches_release(vendor_cache),
                "An installed cache diverged from the pinned candidate package.")
    print('{"installed_candidate_caches":2,"package_members":32}', flush=True)


def run(claude, binary, rounds):
    require(sys.platform == "linux" and os.geteuid() == 1000, "Expected the unprivileged Linux fixture.")
    verify_network()

    embedded_origin, managed_origin = uuid4().hex, uuid4().hex
    original_start = pair.start_clis
    original_claude_init = pair.ClaudeTerminal.__init__
    original_app_server = codexp.AppServer

    def observe(claude_binary, codex_binary, root, providers, count):
        _, provider = providers
        prove_route(codex_binary, provider.server_port)
        install_interpreter(root)
        provider.route_markers = []
        prove_embedded_control(codex_binary, provider, embedded_origin)
        provider.received.clear()
        provider.route_markers.clear()

        with ExitStack() as stack:
            started = False

            def launch(terminal, executable, source, workspace, env):
                nonlocal started
                if not started:
                    attest_installed_caches(root, env)
                    home = Path(env["CODEX_HOME"])
                    require(home.parent == root and home.name == "codex-state", "Unexpected paired fixture home.")
                    set_origin_header(home)
                    # Preserve the already prepared fixture's Python, shims and profile
                    # paths. Only the daemon inherits the managed origin marker.
                    env[VARIABLE] = embedded_origin
                    daemon_env = {**env, VARIABLE: managed_origin}
                    stack.enter_context(managed_server(codex_binary, workspace, daemon_env, home))
                    started = True
                return original_claude_init(terminal, executable, source, workspace, env)

            with (patch.object(pair.ClaudeTerminal, "__init__", launch),
                  patch.object(pair.codexp, "AppServer", partial(original_app_server, use_daemon=True))):
                original_start(claude_binary, codex_binary, root, providers, count)
            require(started, "The managed fixture never started.")
            require(len(provider.route_markers) == len(provider.received) > 0
                    and set(provider.route_markers) == {managed_origin},
                    "The standard resume path did not prove the managed request origin.")
            print("Ordinary Codex resume confirmed the managed origin for every paired request.", flush=True)

    sys.argv = ["native_agent_pair", "--claude", claude, "--rounds", str(rounds)]
    require(binary == pair.shutil.which("codex"), "Unexpected native Codex launcher.")
    with patch.object(pair, "FixtureProvider", MarkedProvider), patch.object(pair, "start_clis", observe):
        pair.main()


if __name__ == "__main__":
    try:
        require(len(sys.argv) in {2, 3}, "Unexpected fixture arguments.")
        rounds = int(sys.argv[2]) if len(sys.argv) == 3 else 1
        require(rounds in {1, 10}, "Unexpected fixture round count.")
        run(sys.argv[1], pair.shutil.which("codex"), rounds)
    except (AssertionError, KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Managed resume diagnostic failed ({type(error).__name__}).", file=sys.stderr)
        raise SystemExit(1) from None
