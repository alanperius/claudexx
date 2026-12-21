"""Prove ordinary native resume uses a managed daemon with isolated providers."""

from contextlib import ExitStack, contextmanager
from functools import partial
import json
import os
from pathlib import Path
import re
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


def log_receipt_timeout(number, terminal, binding, prior, thread, anthropic, openai):
    data = json.loads(binding.read_bytes())
    pending = (data.get("return_pending") or {}).get("receipt")
    expected = re.search(rf"Codex-cycle-{number}-[a-f0-9]{{24}}", json.dumps(openai.received[-1:]))
    finalized = None
    if expected:
        try:
            finalized = terminal.marker_in_finalized_history(expected[0])
        except (AssertionError, KeyError, OSError, ValueError, codexp.h.TransferError):
            pass
    print("WSL2 fresh receipt timeout: " + json.dumps({
        "round": number, "path": "push" if number % 2 else "pull",
        "same_thread": data.get("thread_id") == thread,
        "receipt_changed": bool(pending and pending != prior),
        "next_prompt_matches": bool(pending and data.get("next_prompt_receipt") == pending),
        "resume_matches": bool(pending and data.get("resume_receipt") == pending),
        "finalized_codex_marker": finalized,
        "verified_skill_submissions": terminal.fixture_skill_submissions,
        "anthropic_requests": len(anthropic.captured), "openai_requests": len(openai.received),
    }, sort_keys=True), flush=True)


def verified_composer(terminal_type, original_exercise):
    class CheckedCodex(terminal_type):
        fixture_skill_submissions = 0

        def send(self, value):
            skill_selected = value == b"\r" and self.selected_skill_pending
            result = super().send(value)
            if skill_selected:
                self.fixture_skill_submissions += 1
            return result

    def exercise(claude, terminal, anthropic, openai, binding, board, sid, thread, rounds):
        original_guard = pair.wait_for_armed_receipt
        number = 0

        def guarded(binding_file, prior, thread_id, drain, *args, **kwargs):
            nonlocal number
            number += 1
            try:
                return original_guard(binding_file, prior, thread_id, drain, *args, **kwargs)
            except AssertionError:
                try:
                    log_receipt_timeout(number, terminal, binding_file, prior, thread_id, anthropic, openai)
                except Exception:
                    # Classification must preserve the fixture's original failure.
                    pass
                raise

        with patch.object(pair, "wait_for_armed_receipt", guarded):
            return original_exercise(claude, terminal, anthropic, openai, binding, board, sid, thread, rounds)

    return CheckedCodex, exercise


def run(claude, binary, rounds):
    require(sys.platform == "linux" and os.geteuid() == 1000, "Expected the unprivileged Linux fixture.")
    require([name for _, name in socket.if_nameindex()] == ["lo"], "The fixture contains a non-loopback interface.")

    diagnostics = os.environ.get("CLAUDEXX_WSL_PAIR_DIAGNOSTICS")
    if diagnostics:
        require(Path(pair.__file__).resolve().parent == Path(diagnostics).resolve(strict=True),
                "The ext4 pairing diagnostic module was not loaded.")
        pair.ROOT = Path.cwd().resolve(strict=True)
        print("The ext4 pairing diagnostic module is active on the pinned product export.", flush=True)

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
    with ExitStack() as stack:
        if os.environ.get("CLAUDEXX_WSL_VERIFY_COMPOSER") == "1":
            from observer import ObservedCodex
            terminal, exercise = verified_composer(ObservedCodex, pair.exercise_rounds)
            stack.enter_context(patch.object(pair, "Terminal", terminal))
            stack.enter_context(patch.object(pair, "exercise_rounds", exercise))
            print("Codex skill submission is checked against the live WSL2 composer.", flush=True)
        stack.enter_context(patch.object(pair, "FixtureProvider", MarkedProvider))
        stack.enter_context(patch.object(pair, "start_clis", observe))
        pair.main()


def failure_checkpoint(error):
    modules = {"managed_resume.py": "managed-resume", "probe_native_managed_resume.py": "managed-resume",
               "native_agent_pair.py": "agent-pair", "native_codex.py": "native-codex", "observer.py": "codex-composer",
               "transport.py": "transport", "codexp.py": "bridge"}
    frames = []
    trace = error.__traceback__
    while trace is not None:
        label = modules.get(Path(trace.tb_frame.f_code.co_filename).name)
        if label:
            frames.append(f"{label}:{trace.tb_lineno}")
        trace = trace.tb_next
    return " / ".join(frames[-4:]) or "unclassified"


if __name__ == "__main__":
    try:
        run(sys.argv[1], sys.argv[2], int(sys.argv[3]))
    except (AssertionError, KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Managed resume diagnostic failed ({type(error).__name__}, {failure_checkpoint(error)}).",
              file=sys.stderr)
        raise SystemExit(1) from None
