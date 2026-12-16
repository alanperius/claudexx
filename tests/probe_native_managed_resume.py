"""Prove ordinary native resume uses a managed daemon with isolated providers."""

from contextlib import ExitStack, contextmanager
from functools import partial
import json
import os
import platform
from pathlib import Path
import shlex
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


def run(claude, binary, rounds):
    if sys.platform == "darwin":
        home = Path.home()
        fixture_arch = os.environ.get("CLAUDEXX_HOSTED_ARCH")
        require(os.environ.get("CLAUDEXX_HOSTED_MANAGED_FIXTURE") == "1"
                and fixture_arch in {"arm64", "x86_64"} and platform.machine() == fixture_arch and home.name == "home"
                and home.parent.name.startswith("cx-managed.") and home.parent.parent == Path("/private/tmp")
                and tempfile.gettempdir() == "/private/tmp", "Expected the hosted macOS fixture.")
    else:
        require(sys.platform == "linux" and os.geteuid() == 1000, "Expected the unprivileged Linux fixture.")
        require([name for _, name in socket.if_nameindex()] == ["lo"], "The fixture contains a non-loopback interface.")

    embedded_origin, managed_origin = uuid4().hex, uuid4().hex
    original_start = pair.start_clis
    original_claude_init = pair.ClaudeTerminal.__init__
    original_app_server = codexp.AppServer

    def observe(claude_binary, codex_binary, root, providers, count):
        _, provider = providers
        provider.route_markers = []
        prove_embedded_control(codex_binary, provider, embedded_origin)
        provider.received.clear()
        provider.route_markers.clear()

        with ExitStack() as stack:
            started = False

            def launch(terminal, executable, source, workspace, env):
                nonlocal started
                if not started:
                    home = Path(env["CODEX_HOME"])
                    require(home.parent == root and home.name == "codex-state", "Unexpected paired fixture home.")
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
        run(sys.argv[1], sys.argv[2], int(sys.argv[3]))
    except (AssertionError, KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Managed resume diagnostic failed ({type(error).__name__}).", file=sys.stderr)
        raise SystemExit(1) from None
