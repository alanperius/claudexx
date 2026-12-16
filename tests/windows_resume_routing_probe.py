"""Observe native Windows resume routing in the disposable foreground fixture."""

import json
from pathlib import Path
import shutil
import sys
import time
import tomllib
from uuid import uuid4

from codexp_cli import history, transport
from native_console_fixture import fixture_transcript
from windows_native_console import WindowsTerminal
from windows_native_roundtrip import run_launcher_probe


OUTCOMES = {
    "background server has incompatible feature settings": "feature-recovery",
    "cannot use the background server": "daemon-recovery",
    "1 hook is new or changed": "hook-trust",
    "the requested app-server socket is not available": "missing-socket",
    "failed to connect to remote app server": "connection-failed",
}
MODES = {
    "ordinary": (),
    "invocation-feature-override": ("-c", "features.daemon_auto_start=false"),
    "explicit-local": ("--remote", "unix://"),
}
SETTING_LABELS = frozenset({"windows", "features", "analytics", "feedback", "model", "model_provider",
                            "approval_policy", "default_permissions", "sandbox_mode", "notice", "projects",
                            "plugins", "tui", "updater", "remoteControlEnabled", "shutdownGraceSeconds"})


def setting_change(before, after, parse):
    if before == after:
        return {"kind": "unchanged"}
    try:
        old, new = (parse(data.decode("utf-8")) for data in (before, after))
    except (UnicodeError, ValueError):
        return {"kind": "unclassified"}
    if not isinstance(old, dict) or not isinstance(new, dict):
        return {"kind": "unclassified"}
    changed = (old.keys() ^ new.keys()) | {name for name in old.keys() & new.keys() if old[name] != new[name]}
    if not changed:
        return {"kind": "reserialized"}
    return {"kind": "semantic-change", "recognized_keys": sorted(changed & SETTING_LABELS),
            "other_key_count": len(changed - SETTING_LABELS)}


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


def prepare_resume_paths(workspace, env, claude_cache, openai, anthropic):
    root = Path(env["CLAUDEXX_HOSTED_FIXTURE_ROOT"]).resolve(strict=True)
    home = Path(env["CODEX_HOME"]).resolve(strict=True)
    if home != root / "codex" or not workspace.resolve(strict=True).is_relative_to(root):
        raise AssertionError("The Windows probe needs its assigned disposable profile.")
    launcher = claude_cache / "bin/codexp.py"
    if not launcher.resolve(strict=True).is_relative_to(root):
        raise AssertionError("The launcher must belong to the isolated package cache.")
    prepared = {}
    for label in (*MODES, "missing-socket"):
        # Prepare via owned stdio before the foreground server exists. Its
        # loaded-thread list will then witness attachment independently.
        assert transport.daemon_socket(home) is None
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
        prepared[label] = thread, binding
    assert not openai.received and not anthropic.captured
    return prepared


def compare_resume_paths(codex, workspace, env, server, prepared, openai, anthropic, progress):
    root = Path(env["CLAUDEXX_HOSTED_FIXTURE_ROOT"]).resolve(strict=True)
    home = Path(env["CODEX_HOME"]).resolve(strict=True)
    config = home / "config.toml"
    daemon_settings = home / "app-server-daemon/settings.json"
    # This measures startup routing only. Remove the plugin from the isolated
    # Codex catalog instead of approving its hooks to advance the console.
    # Preparation already ran through the exact installed Claude package.
    status, _, _ = run_launcher_probe([codex, "plugin", "remove", "claudexx@claudexx-local"], workspace, env, b"")
    if status:
        raise AssertionError("Could not remove the isolated routing fixture plugin.")
    progress("Removed the disposable Codex plugin before observing route selection; hook trust was not changed.")
    initial = config.read_bytes(), daemon_settings.read_bytes()
    prior = initial
    transitions = {}

    def observe_settings(label):
        nonlocal prior
        current = config.read_bytes(), daemon_settings.read_bytes()
        transitions[label] = {"config": setting_change(prior[0], current[0], tomllib.loads),
                              "daemon": setting_change(prior[1], current[1], json.loads)}
        progress(f"Settings diagnostic {label}: {json.dumps(transitions[label], sort_keys=True)}")
        prior = current

    def loaded(thread):
        return thread in server.request("thread/loaded/list", {}, timeout=3)["data"]

    outcomes = {}
    for label, flags in MODES.items():
        thread, binding = prepared[label]
        before = binding.read_bytes()
        outcomes[label] = observe(codex, workspace, env, thread, flags, loaded)
        progress(f"Native route {label}: {outcomes[label]}.")
        observe_settings(label)
        assert binding.read_bytes() == before

    absent_home = root / "absent-codex"
    absent_home.mkdir()
    shutil.copyfile(config, absent_home / "config.toml")
    thread, _ = prepared["missing-socket"]
    absent = observe(codex, workspace, {**env, "CODEX_HOME": str(absent_home)}, thread, MODES["explicit-local"], loaded)
    progress(f"Explicit route with no socket: {absent}.")
    observe_settings("missing-socket")
    assert not openai.received and not anthropic.captured
    progress("No provider requests or terminal input in the resume-routing probe.")
    assert absent == "missing-socket"
    assert outcomes["explicit-local"] == "verified-foreground"
    assert initial == (config.read_bytes(), daemon_settings.read_bytes())
    return {"routes": outcomes, "missing_socket": absent, "persistent_settings_preserved": True,
            "routing_probe_without_installed_codex_plugin": True, "model_requests": 0, "terminal_input_sent": 0}
