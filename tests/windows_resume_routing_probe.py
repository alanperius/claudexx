"""Observe native Windows resume routing in the disposable foreground fixture."""

import json
from pathlib import Path
import shutil
import sys
import time
from uuid import uuid4

from codexp_cli import history
from native_console_fixture import fixture_transcript
from windows_native_console import WindowsTerminal
from windows_native_roundtrip import run_launcher_probe


OUTCOMES = {
    "background server has incompatible feature settings": "feature-recovery",
    "cannot use the background server": "daemon-recovery",
    "the requested app-server socket is not available": "missing-socket",
    "failed to connect to remote app server": "connection-failed",
}


def observe(codex, workspace, env, thread, options, loaded):
    if loaded(thread):
        raise AssertionError("Unexpected loaded thread before opening the native command.")
    terminal = WindowsTerminal([str(codex), *options, "resume", thread, "--no-alt-screen"], workspace, env)
    try:
        until = time.monotonic() + 16
        while time.monotonic() < until:
            display = terminal.return_view().lower()
            normalized = " ".join(display.split())
            raw = bytes(terminal.output).lower()
            if loaded(thread):
                return "verified-foreground"
            for signature, outcome in OUTCOMES.items():
                if signature in normalized or signature.encode() in raw:
                    return outcome
            if terminal.terminal.closed:
                return "closed-without-attachment"
            time.sleep(0.1)
        return "no-verified-attachment"
    finally:
        # Never type into a modal. Terminate only the owned ConPTY child.
        terminal.terminal.close()


def compare_resume_paths(codex, workspace, env, server, claude_cache, openai, anthropic, progress):
    root = Path(env["CLAUDEXX_HOSTED_FIXTURE_ROOT"]).resolve(strict=True)
    home = Path(env["CODEX_HOME"]).resolve(strict=True)
    if home != root / "codex" or not workspace.resolve(strict=True).is_relative_to(root):
        raise AssertionError("The Windows probe needs its assigned disposable profile.")
    count = len(openai.received), len(anthropic.captured)
    config = home / "config.toml"
    daemon_settings = home / "app-server-daemon/settings.json"
    initial = config.read_bytes(), daemon_settings.read_bytes()
    launcher = claude_cache / "bin/codexp.py"
    if not launcher.resolve(strict=True).is_relative_to(root):
        raise AssertionError("The launcher must belong to the isolated package cache.")

    def loaded(thread):
        return thread in server.request("thread/loaded/list", {}, timeout=3)["data"]

    def prepare():
        area = root / ("resume-" + uuid4().hex[:8])
        profile = area / "claude"
        profile.mkdir(parents=True)
        sid, source = fixture_transcript(profile, workspace, "2.1.347")
        bridge = area / "bridge"
        prepare_env = {**env, "CLAUDE_CONFIG_DIR": str(profile), "CODEXP_HOME": str(bridge)}
        payload = json.dumps({"session_id": sid, "transcript_path": str(source), "command_args": "--no-copy"}).encode()
        status, stdout, _ = run_launcher_probe([sys.executable, "-I", "-B", str(launcher), "_mod-command"],
                                               workspace, prepare_env, payload)
        if status or not stdout.strip() or len(stdout) > 2048:
            raise AssertionError("The isolated prepare flow did not produce bounded structured output.")
        thread = history.session_id(json.loads(stdout.splitlines()[-1])["thread_id"])
        assert thread != sid
        binding, = bridge.rglob("binding.json")
        assert json.loads(binding.read_bytes())["thread_id"] == thread
        until = time.monotonic() + 16
        while loaded(thread):
            if time.monotonic() >= until:
                raise AssertionError("The thread stayed loaded after preparation disconnected.")
            time.sleep(0.2)
        return thread, binding

    modes = {
        "ordinary": (),
        "invocation-feature-override": ("-c", "features.daemon_auto_start=false"),
        "explicit-local": ("--remote", "unix://"),
    }
    outcomes = {}
    for label, flags in modes.items():
        thread, binding = prepare()
        before = binding.read_bytes()
        outcomes[label] = observe(codex, workspace, env, thread, flags, loaded)
        progress(f"Native route {label}: {outcomes[label]}.")
        assert binding.read_bytes() == before

    absent_home = root / "absent-codex"
    absent_home.mkdir()
    shutil.copyfile(config, absent_home / "config.toml")
    thread, _ = prepare()
    absent = observe(codex, workspace, {**env, "CODEX_HOME": str(absent_home)}, thread, modes["explicit-local"], loaded)
    progress(f"Explicit route with no socket: {absent}.")
    assert absent == "missing-socket"
    assert outcomes["explicit-local"] == "verified-foreground"
    assert initial == (config.read_bytes(), daemon_settings.read_bytes())
    assert count == (len(openai.received), len(anthropic.captured)) == (0, 0)
    return {"routes": outcomes, "missing_socket": absent, "persistent_settings_preserved": True,
            "model_requests": 0, "terminal_input_sent": 0}
