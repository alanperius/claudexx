"""Opt-in POSIX comparison with an isolated, credential-free Codex CLI.

Run only inside the disposable offline test environment. Only the local loopback responder. No shared
daemon or user shell. The wrapper cases exercise the real stdio app-server
process, not a particular third-party version of a terminal emulator.
"""
import json
from pathlib import Path
import os
import shutil
import stat
import threading
from http.server import ThreadingHTTPServer
import subprocess
import sys
import time
import uuid

from codexp_cli import codexp, platform_paths
from native_codex import native_environment, tui, FixtureProvider
from test_overnight import row, line


def snapshot(result, cwd):
    assert Path(result["cwd"]).samefile(cwd)
    current = codexp.active_permissions(result)
    assert current != codexp.PREPARATION_PERMISSIONS
    # Compare complete policies in memory. Report no paths, IDs or config bodies.
    for field in ("model", "modelProvider", "approvalPolicy", "sandbox"):
        assert result.get(field) is not None, field
    return {k: result.get(k) for k in (
        "model", "modelProvider", "reasoningEffort", "approvalPolicy", "approvalsReviewer",
        "sandbox", "activePermissionProfile")}


def wrappers(root, binary):
    result = {"direct": binary}
    zsh = shutil.which("zsh")
    assert zsh, "zsh unavailable. Shell comparison was not run."
    if zsh:
        for name, define in (
            ("alias", "alias fixture_codex='command codex'"),
            ("function", 'fixture_codex() { command codex "$@"; }'),
            ("terminal", 'fixture_codex() { local here="$PWD"; cd -- "$here" || exit 1; command codex "$@"; }'),
        ):
            executable = root / name
            executable.write_text(f"#!{zsh} -f\n{define}\nfixture_codex \"$@\"\n")
            executable.chmod(0o700)
            result[name] = str(executable)
    return result


def same_files(paths):
    return [(p.stat().st_ino, stat.S_IMODE(p.stat().st_mode), p.read_bytes()) for p in paths]


def scenario(root, binary, mode, provider):
    root.mkdir(mode=0o700)
    env, cwd, home = native_environment(root, binary, provider.server_port)
    env.update(PYTHONDONTWRITEBYTECODE="1", ZDOTDIR=str(root / "home"),
               PATH=os.pathsep.join((str(Path(shutil.which("python3")).parent), env["PATH"])))
    assert Path(shutil.which("codex", path=env["PATH"])).samefile(binary)
    settings = home / "config.toml"
    content = 'model_reasoning_effort = "low"\n' + settings.read_text()
    files = [settings]
    if mode in ("project", "untrusted"):
        (cwd / ".git").mkdir()
        local = cwd / ".codex/config.toml"
        local.parent.mkdir()
        local.write_text('approval_policy = "on-request"\nmodel_reasoning_effort = "medium"\n')
        files.append(local)
        if mode == "untrusted":
            content = content.replace('trust_level = "trusted"', 'trust_level = "untrusted"')
    elif mode == "legacy":
        content = content.replace('default_permissions = ":workspace"', 'sandbox_mode = "read-only"')
    elif mode == "named":
        content = content.replace('default_permissions = ":workspace"', 'default_permissions = "review"')
        content += '\n[permissions.review.filesystem]\n":root" = "read"\n[permissions.review.network]\nenabled = false\n'
    elif mode == "profile":
        profile_config = home / "profiles/review.toml"
        profile_config.parent.mkdir(exist_ok=True)
        profile_config.write_text('model_reasoning_effort = "medium"\napproval_policy = "on-request"\n')
        files.append(profile_config)
    else:
        assert mode == "ordinary"
    other = root / "other terminal"
    other.mkdir()
    content += f'\n[projects.{json.dumps(str(other))}]\ntrust_level = "trusted"\n'
    settings.write_text(content)
    profile = root / "claude"
    project = profile / "projects" / "-test"
    project.mkdir(parents=True)
    env["CLAUDE_CONFIG_DIR"] = str(profile)
    sid = str(uuid.uuid4())
    source = project / f"{sid}.jsonl"
    source.write_bytes(line(row(sid, "start", "user", "Synthetic request. Preserve native settings.", cwd=str(cwd))))
    files.append(source)
    before = same_files(files)
    launchers = wrappers(root, binary) if mode == "ordinary" else {"direct": binary}
    if mode == "profile":
        # The CLI accepts --profile for resume, not app-server. It belongs in the
        # user's interactive alias, never in the bridge's stdio command.
        selected = root / "selected"
        selected.write_text('#!/bin/sh\nexec codex --profile review --no-daemon "$@"\n')
        selected.chmod(0o700)

    def connect(executable):
        return codexp.AppServer(executable, cwd, env, deadline=time.monotonic() + 20)

    def resume(executable, thread):
        with connect(executable) as server:
            result = server.request("thread/resume", {"threadId": thread, "excludeTurns": True})
            assert result["thread"]["id"] == thread
            return snapshot(result, cwd)

    reference = None
    for name, executable in launchers.items():
        with connect(executable) as server:
            initial = server.request("thread/start", {"cwd": str(cwd)})
            control = initial["thread"]["id"]
            start = snapshot(initial, cwd)
            server.request("thread/inject_items", {"threadId": control, "items": [
                codexp.item("assistant", "Synthetic control. No tool use.")]})
        expected = resume(executable, control)
        assert reference is None or expected == reference
        reference = expected
        assert expected == start, "native start and resume differ before the bridge"
        assert expected["modelProvider"] == "fixture" and expected["model"] == "fixture"
        assert expected["approvalPolicy"] == "on-request" and expected["approvalsReviewer"] == "user"
        if mode not in ("legacy", "named"):
            assert expected["activePermissionProfile"]["id"] == ":workspace"
            assert expected["sandbox"]["type"] == "workspaceWrite"
        if mode != "project":
            assert expected["reasoningEffort"] == "low"
        if mode == "project":
            assert expected["reasoningEffort"] == "medium", "configuration layer was not applied"
        if mode == "named":
            assert expected["activePermissionProfile"]["id"] == "review"
        if mode == "legacy":
            assert expected["sandbox"]["type"] == "readOnly"

    launcher = Path(__file__).resolve().parents[1] / "plugins/claudexx/bin/codexp"
    arguments = "--no-copy" + (" --codex-alias selected" if mode == "profile" else "")
    request = json.dumps(dict(session_id=sid, transcript_path=str(source), command_args=arguments))
    binding = platform_paths.profile_state(Path(env["CODEXP_HOME"]), profile) / "sessions" / sid / "binding.json"
    previous = None
    posts = len(provider.received)
    for phase in ("first", "reuse"):
        child = subprocess.run([launcher, "_mod-command"], input=request, capture_output=True,
                               text=True, cwd=cwd, env=env, timeout=40)
        assert child.returncode == 0, (mode, phase, "mod-command")
        output = json.loads(child.stdout.splitlines()[-1])
        state = json.loads(binding.read_bytes())
        current = output["thread_id"]
        assert output["alias"] == ("selected" if mode == "profile" else "codex")
        assert output["alias_source"] == ("specified" if mode == "profile" else
                                           "default" if phase == "first" else "saved")
        assert output["copy"] is False and not output.get("no_daemon")
        assert uuid.UUID(current).version and current != sid
        assert len(provider.received) == posts
        assert current == state["thread_id"] and previous in (None, current)
        assert not state.get("restore_permissions") and not state.get("pending_injection")
        assert state["native_permissions"] == (reference["activePermissionProfile"] or {}).get("id")
        for name, executable in launchers.items():
            actual = resume(executable, current)
            assert actual == reference, (mode, phase, name, [k for k in actual if actual[k] != reference[k]])
            print("native permission parity", mode, phase, name, flush=True)
        assert same_files(files) == before
        assert not os.path.lexists(home / "auth.json")
        assert not os.path.lexists(home / "app-server-control/app-server-control.sock")
        previous = current
    if mode == "profile":
        # Exercise the same alias and UUID shown by the Mod. Keep the fixture
        # embedded to avoid touching an existing control socket.
        efforts = []
        for thread, expected in ((control, "Synthetic control."), (current, "Synthetic request.")):
            with connect(binary) as server:
                server.request("thread/name/set", {"threadId": thread, "name": "Synthetic permissions"})
            assert len(provider.received) == posts
            tui([str(selected), "resume", thread], other, env, "Synthetic parity check.", provider,
                choose_session_directory=True)
            posts += 1
            assert len(provider.received) == posts
            body = provider.received[-1]
            assert expected in json.dumps(body["input"]) and body["model"] == "fixture"
            efforts.append(body["reasoning"]["effort"])
            assert same_files(files) == before
        assert efforts[0] == efforts[1] and efforts[0] in ("low", "medium")
        print("Profile resume control and transfer match, alternate cwd, effort", efforts[0])


if __name__ == "__main__":
    assert __debug__ and sys.platform in ("darwin", "linux")
    assert os.environ["CLAUDEXX_ISOLATED_TEST"] == "1"
    directory = Path(sys.argv[1])
    assert directory.resolve(strict=True) == directory and not any(directory.iterdir())
    assert directory.stat().st_uid == os.geteuid() and stat.S_IMODE(directory.stat().st_mode) == 0o700
    executable = shutil.which("codex")
    assert executable and Path(executable).is_absolute()
    with ThreadingHTTPServer(("127.0.0.1", 0), FixtureProvider) as provider:
        provider.received = []
        worker = threading.Thread(target=provider.serve_forever)
        worker.start()
        try:
            for setting in ("ordinary", "named", "legacy", "project", "untrusted", "profile"):
                scenario(directory / setting, executable, setting, provider)
        finally:
            provider.shutdown()
            worker.join(timeout=3)
            assert not worker.is_alive()
