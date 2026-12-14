"""Opt-in native Codex acceptance using a local deterministic provider and disposable state."""

import errno
import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import pty
import re
import select
import shlex
import signal
import struct
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import termios
import threading
import time
import uuid

from codexp_cli import bridge, codexp, platform_paths
from test_overnight import row, line


class FixtureProvider(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.received.append(body)
        hold_request = getattr(self.server, "hold_request", None)
        if hold_request and "Synthetic in-flight turn 88." in json.dumps(body):
            self.server.request_held.set()
            hold_request.wait(timeout=15)
        ix = len(self.server.received)
        request_id = f"synthetic-response-{ix}"
        item = {"id": f"msg_synthetic_{ix}", "type": "message", "role": "assistant", "status": "completed",
                "content": [{"type": "output_text", "text": "Fixture native runner verified the test response.",
                             "annotations": []}]}
        response = {"id": request_id, "object": "response", "model": "fixture",
                    "status": "completed", "output": [item],
                    "usage": {"input_tokens": 300, "output_tokens": 12, "total_tokens": 312,
                              "input_tokens_details": {"cached_tokens": 0},
                              "output_tokens_details": {"reasoning_tokens": 0}}}
        packets = [
            {"type": "response.created", "response": dict(response, status="in_progress", output=[])},
            {"type": "response.output_item.added", "output_index": 0,
             "item": dict(item, status="in_progress", content=[])},
            {"type": "response.output_text.delta", "output_index": 0, "content_index": 0,
             "item_id": item["id"], "delta": item["content"][0]["text"]},
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": response},
        ]
        data = "".join(f"data: {json.dumps(packet)}\n\n" for packet in packets).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def native_environment(root, binary, port):
    home = root / "home"
    sandbox = root / "codex-state"
    workspace = root / "workspace with spaces"
    for path in (home, sandbox, workspace, root / "tmp"):
        path.mkdir(mode=0o700)
    # Keep the native daemon on the installed test binary. The CLI's separate updater
    # otherwise outlives `daemon stop` and can try to update from the network.
    daemon_state = sandbox / "app-server-daemon"
    daemon_state.mkdir(mode=0o700)
    (daemon_state / "settings.json").write_text(json.dumps({"updater": {"autoUpdateEnabled": False}}))
    env = {"HOME": str(home), "CODEX_HOME": str(sandbox), "CODEXP_HOME": str(root / "bridge-state"),
           "CODEXP_WORKSPACE": str(workspace), "TERM": "xterm-256color", "SHELL": "/bin/zsh",
           "PATH": os.pathsep.join([str(Path(binary).parent), "/usr/bin", "/bin"]),
           "GIT_ALLOW_PROTOCOL": "file",
           "TMPDIR": str(root / "tmp"), "XDG_DATA_HOME": str(root / "data"),
           "XDG_CONFIG_HOME": str(root / "config"), "XDG_STATE_HOME": str(root / "state")}
    configuration = f'''model = "fixture"
model_provider = "fixture"
model_context_window = 32768
cli_auth_credentials_store = "file"
default_permissions = ":workspace"
approval_policy = "on-request"
[analytics]
enabled = false
[feedback]
enabled = false
[model_providers.fixture]
name = "Fixture"
base_url = "http://127.0.0.1:{port}/v1"
wire_api = "responses"
requires_openai_auth = false
supports_websockets = false
[projects.{json.dumps(str(workspace))}]
trust_level = "trusted"
'''
    (sandbox / "config.toml").write_text(configuration)
    return env, workspace, sandbox


def complete_turn(server, thread_id, prompt):
    start = server.request("turn/start", {"threadId": thread_id,
                                        "input": [{"type": "text", "text": prompt}]})
    turn = start["turn"]["id"]
    deadline = time.monotonic() + 15
    early = iter(server.early_events)
    while True:
        event = next(early, None)
        if event is None:
            event = server.receive(deadline)
        params = event.get("params", {})
        if event.get("method") == "turn/completed" and params.get("turn", {}).get("id") == turn:
            status = params["turn"].get("status")
            if status != "completed":
                raise AssertionError(f"Native fixture turn status: {status}")
            return turn


def tui(command, cwd, env, prompt, endpoint, *, choose_session_directory=False):
    pid, master = pty.fork()
    if pid == 0:
        os.chdir(cwd)
        os.execve(command[0], command, env)
    fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 36, 112, 0, 0))
    before = len(endpoint.received)
    deadline = time.monotonic() + 16
    output = bytearray()
    sent = False
    directory_selected = not choose_session_directory
    selection_position = 0
    menu_ready_at = None
    last_selection = None
    exited = False
    exit_sent_at = None
    status = None
    try:
        while time.monotonic() < deadline:
            if select.select([master], [], [], 0.05)[0]:
                try:
                    output.extend(os.read(master, 32_768))
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
            if choose_session_directory and not sent:
                visible = re.sub(rb"\x1b\[[0-?]*[ -/]*[@-~]", b"", bytes(output[-8000:]))
                condensed = re.sub(rb"\s+", b"", visible.lower())
                menu = b"workingdirectory" in condensed and b"escusesession" in condensed
                now = time.monotonic()
                if menu and menu_ready_at is None:
                    menu_ready_at = now
                if menu and now - menu_ready_at > 0.3 and (last_selection is None or now - last_selection > 1):
                    if last_selection is None or b"Resuming session" not in output[selection_position:]:
                        if last_selection is None:
                            selection_position = len(output)
                        os.write(master, b"\x1b")
                        last_selection = now
                        directory_selected = True
            ready = (b"state=idle:app=codex" in output[selection_position:] if choose_session_directory
                     else b"Ask Codex" in output or b"state=idle:app=codex" in output)
            if directory_selected and not sent and ready:
                os.write(master, b"\x1b[200~" + prompt.encode() + b"\x1b[201~\r")
                sent = True
            if sent and b"state=done:app=codex" in output and len(endpoint.received) > before:
                if not exited or time.monotonic() - exit_sent_at > 2:
                    os.write(master, b"/exit\r")
                    exited = True
                    exit_sent_at = time.monotonic()
            ended, code = os.waitpid(pid, os.WNOHANG)
            if ended:
                status = code
                break
        if status is None or os.waitstatus_to_exitcode(status) != 0 or not exited:
            tail = re.sub(rb"\x1b\[[0-?]*[ -/]*[@-~]", b"", bytes(output[-2500:]))
            raise AssertionError(f"Native fixture TUI did not complete ({sent=}, {exited=}, "
                                 f"requests={len(endpoint.received) - before}): {tail.decode(errors='replace')!r}")
        return bytes(output).decode(errors="replace")
    finally:
        if status is None:
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            os.waitpid(pid, 0)
        os.close(master)


def installed_round_trips(root, env, cwd, endpoint):
    profile = root / "isolated Claude fixture"
    folder = profile / "projects" / "-same-opening"
    folder.mkdir(parents=True)
    source_a, source_b = (str(uuid.uuid4()) for _ in range(2))
    file_a, file_b = (folder / f"{sid}.jsonl" for sid in (source_a, source_b))
    sentinel_a, sentinel_b = "ORIGIN-A-amber8132", "ORIGIN-B-cobalt2765"
    file_a.write_bytes(line(row(source_a, "au", "user", sentinel_a + " Keep YAML ordering.", cwd=str(cwd))) +
                       line(row(source_a, "aa", "assistant", "Reject TOML. Next verify three logs.", "au")))
    file_b.write_bytes(line(row(source_b, "bu", "user", sentinel_b + " Restrict to CSV.", cwd=str(cwd))) +
                       line(row(source_b, "ba", "assistant", "Reject XML. Next inspect one file.", "bu")))
    os.utime(file_a, (1_700_000_000, 1_700_000_000))
    bindir = root / "bin with spaces"
    fixture_env = {key: value for key, value in env.items() if key != "CODEXP_HOME"}
    fixture_env["PATH"] = str(bindir) + os.pathsep + fixture_env["PATH"]
    installer = Path(__file__).resolve().parents[1] / "install.py"
    args = [sys.executable, "-B", str(installer), "install", "--profile-dir", str(profile),
            "--bin-dir", str(bindir), "--workspace", str(cwd), "--with-return",
            "--claude-command", "fictional-profile"]
    subprocess.run(args, env=fixture_env, cwd=cwd, check=True, capture_output=True, timeout=8)
    cli = bindir / "codexp"
    clipboard = bindir / "pbcopy"
    clipboard.write_text('#!/bin/sh\nexec /bin/cat > "$CODEXP_FIXTURE_CLIPBOARD"\n')
    clipboard.chmod(0o700)
    fixture_env["CODEXP_FIXTURE_CLIPBOARD"] = str(root / "simulated-clipboard")
    copied = Path(fixture_env["CODEXP_FIXTURE_CLIPBOARD"])
    hooks = json.loads((profile / "settings.json").read_text())["hooks"]

    def hook(event, **payload):
        command = shlex.split(hooks[event][-1]["hooks"][0]["command"])
        result = subprocess.run(command, input=json.dumps({"hook_event_name": event,
                                "session_id": source_a, "transcript_path": str(file_a), **payload}),
                                env=fixture_env, cwd=cwd, text=True, capture_output=True, check=True, timeout=8)
        return json.loads(result.stdout) if result.stdout else None

    generated = hook("UserPromptExpansion", expansion_type="slash_command", command_name="to-codex",
                     command_source="userSettings", command_args="--max --copy --offer-return --copy-return")
    assert copied.read_text() == generated["reason"]
    command = [str(cli), *shlex.split(generated["reason"])[1:]]
    before = len(endpoint.received)
    previous = "aa"
    binding = None
    return_ids = set()
    for cycle in range(3):
        requirement = (f"Changed requirement fixture-{cycle}: verify round {cycle}. Use one journal, "
                       "reject fan-out, record 3/3 tests passed, then review the next sample.")
        outcome = tui(command, cwd, fixture_env, requirement, endpoint)
        assert f"fictional-profile --resume {source_a}" in outcome
        assert copied.read_text().startswith(f"fictional-profile --resume {source_a} ")
        assert "Changed requirement" not in copied.read_text()
        state_location = platform_paths.profile_state(
            Path(fixture_env["HOME"]) / "Library" / "Application Support" / "codexp", profile)
        record = json.loads((state_location / "sessions" / source_a / "binding.json").read_text())
        if binding:
            assert record["thread_id"] == binding
        binding = record["thread_id"]
        receipt = record["return_pending"]["receipt"]
        assert receipt not in return_ids
        return_ids.add(receipt)
        prompt = bridge.prompt(source_a, receipt)
        result = hook("UserPromptSubmit", prompt=prompt)
        attached = result["hookSpecificOutput"]["additionalContext"]
        assert requirement in attached
        for older in range(cycle):
            assert f"requirement fixture-{older}" not in attached
        assert sentinel_b not in attached
        reply = bridge.review_marker(receipt) + " fixture acknowledgement"
        hook("Stop", last_assistant_message=reply, stop_hook_active=False)
        with file_a.open("ab") as out:
            user_id, agent_id = f"receipt-{cycle}", f"review-{cycle}"
            out.write(line(row(source_a, user_id, "user", prompt, previous)))
            out.write(line(row(source_a, agent_id, "assistant", reply, user_id)))
            previous = f"delta-{cycle}"
            out.write(line(row(source_a, previous, "user", f"Claude-only update marker-{cycle}", agent_id)))
    native_payloads = [json.dumps(data, ensure_ascii=False) for data in endpoint.received[before:]]
    relevant = [data for data in native_payloads if sentinel_a in data]
    assert len(relevant) == 3, f"Native provider saw {len(native_payloads)} calls, {len(relevant)} with origin evidence."
    assert all(sentinel_b not in data for data in native_payloads)
    for cycle, data in enumerate(relevant):
        assert data.count(sentinel_a) == 1
        assert "Keep YAML ordering" in data and "Reject TOML" in data and "Next verify three logs" in data
        for older in range(cycle):
            assert f"requirement fixture-{older}" in data
            assert data.count(f"Claude-only update marker-{older}") == 1
        assert "[codexp:return-review]" not in data
    refresh = [cli, "--resume-codex", binding, "--refresh-context", "--quiet"]
    preview = subprocess.check_output([*refresh, "--preview"], env=fixture_env, cwd=cwd, timeout=10)
    assert json.loads(preview)["thread_id"] == binding
    subprocess.run(refresh, env=fixture_env, cwd=cwd, timeout=10, check=True, capture_output=True)
    again = subprocess.check_output([*refresh, "--preview"], env=fixture_env, cwd=cwd, timeout=10)
    assert json.loads(again)["new_excerpts"] == 0
    native_exec = shutil.which("codex", path=fixture_env["PATH"])
    with codexp.AppServer(native_exec, cwd, fixture_env) as server:
        server.request("thread/resume", {"threadId": binding, "excludeTurns": True})
        complete_turn(server, binding, "Verify refreshed context in the synthetic history.")
    model_requests = [json.dumps(body) for body in endpoint.received if "Claude-only update marker-2" in json.dumps(body)]
    assert len(model_requests) == 1 and model_requests[0].count("Claude-only update marker-2") == 1
    assert "requirement fixture-0" in model_requests[0]
    return {"cycles": 3, "native_tui": True, "sqlite_archive": True, "real_claude_process": False,
            "return_hooks": "installed, synthetic events", "other_origin_excluded": True,
            "same_thread_reused": True, "exit_generated_return": True, "history_no_duplicates": True,
            "refresh_applied_and_idempotent": True, "simulated_clipboard": True}


def direct_mod_round_trips(root, env, cwd, endpoint):
    profile = root / "native Mod source fixture"
    project = profile / "projects" / "-common-folder"
    project.mkdir(parents=True)
    identifiers = [str(uuid.uuid4()) for _ in range(10)]
    source_id = identifiers[1]
    source = project / f"{source_id}.jsonl"
    for index, sid in enumerate(identifiers):
        (project / f"{sid}.jsonl").write_bytes(line(row(
            sid, "first", "user", f"Fixture branch decision {index}. Keep the order.", cwd=str(cwd))))
    other_cwd = root / "other shell directory"
    other_cwd.mkdir()
    with (Path(env["CODEX_HOME"]) / "config.toml").open("a") as configuration:
        configuration.write(f"\n[projects.{json.dumps(str(other_cwd))}]\ntrust_level = \"trusted\"\n")
    package = root / "marketplace cache beta candidate"
    package.mkdir()
    repository = Path(__file__).resolve().parents[1]
    for folder in ("bin", "codexp_cli"):
        shutil.copytree(repository / "plugins" / "claudexx" / folder, package / folder, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(repository / "plugins" / "claudexx" / "LICENSE", package / "LICENSE")
    launcher = package / "bin" / "codexp"
    fixture_env = {**env, "CLAUDE_CONFIG_DIR": str(profile),
                   "PATH": os.pathsep.join((str(Path(sys.executable).parent), env["PATH"]))}
    executable = shutil.which("codex", path=env["PATH"])

    def invoke(action, *, error=None, **payload):
        existing = len(endpoint.received)
        result = subprocess.run([launcher, action], cwd=other_cwd, input=json.dumps({
            "session_id": source_id, "transcript_path": str(source), **payload}),
            capture_output=True, env=fixture_env, timeout=20, text=True)
        records = [json.loads(row) for row in result.stdout.splitlines()]
        if error:
            assert result.returncode != 0 and error in records[-1].get("error", ""), records[-1:]
            assert "thread_id" not in records[-1] and "command" not in records[-1], records[-1:]
        else:
            assert result.returncode == 0, (result.stderr, records[-1:] or result.stdout)
        assert len(endpoint.received) == existing, "Local Mod preparation must not run a model turn."
        return records

    initial = invoke("_mod-command", command_args="--claude-alias claude-work")
    details = initial[-1]
    thread_id = details["thread_id"]
    assert thread_id != source_id and details["alias"] == "codex" and details["mode"] == "max"
    assert (details["alias_source"], details["claude_alias"], details["claude_alias_source"]) == (
        "default", "claude-work", "specified")
    assert any("of stage" in part.get("progress", "") for part in initial)
    binding_dir = platform_paths.profile_state(Path(fixture_env["CODEXP_HOME"]), profile) / "sessions" / source_id
    bind_file = binding_dir / "binding.json"
    bound = json.loads(bind_file.read_text())
    assert bound["thread_id"] == thread_id and bound["claude_command"] == "claude-work"
    assert not bound.get("pending_injection") and bound["native_reference"]
    assert bound["native_permissions"] == ":workspace"
    assert Path(bound["history_launcher"]).is_file()
    moved = package.rename(root / "marketplace cache beta renamed")
    assert not launcher.exists()
    launcher = moved / "bin" / "codexp"
    lookup = subprocess.run([bound["history_launcher"], "history", source_id, "--profile-dir", str(profile)],
                            capture_output=True, cwd=other_cwd, env=fixture_env, timeout=10, text=True, check=True)
    assert "Fixture branch decision 1." in lookup.stdout and "Fixture branch decision 9." not in lookup.stdout
    with codexp.AppServer(executable, other_cwd, env) as server:
        assert bridge.read_native_thread(server, thread_id)["id"] == thread_id

    before = len(endpoint.received)
    tui([executable, "resume", thread_id], other_cwd, env, "Synthetic native Codex decision 41.", endpoint,
        choose_session_directory=True)
    first = json.dumps(endpoint.received[before])
    assert first.count("Fixture branch decision 1.") == 1 and "Fixture branch decision 9." not in first
    assert bound["history_launcher"] in first
    assert (Path(env["CODEX_HOME"]) / "app-server-control" / "app-server-control.sock").is_symlink()
    packet = invoke("_mod-return", command_args="--copy-return --show-receipt")[-1]
    assert packet["command"] == f"claude-work --resume {source_id}"
    assert packet["copy_return"] and packet["record_count"] > 0
    receipt, = re.findall(r"Codexp return receipt ([a-f0-9-]+)", packet["receipt"])
    value = json.loads((binding_dir / (receipt + ".return.json")).read_text())
    assert any("Synthetic native Codex decision 41." in item.get("text", "") for item in value["records"])
    context = invoke("_plugin-return-hook", hook_event_name="UserPromptSubmit", prompt="What changed?")[-1]
    assert "Synthetic native Codex decision 41." in context["hookSpecificOutput"]["additionalContext"]
    invoke("_plugin-return-stop", hook_event_name="Stop", last_assistant_message=bridge.review_marker(receipt))

    assert invoke("_mod-command", command_args="--codex-alias codexp")[-1]["alias"] == "codexp"
    unchanged = invoke("_mod-command")[-1]
    assert (unchanged["alias"], unchanged["thread_id"]) == ("codexp", thread_id)
    assert (unchanged["alias_source"], unchanged["claude_alias"], unchanged["claude_alias_source"]) == (
        "saved", "claude-work", "saved")
    with source.open("ab") as out:
        out.write(line(row(source_id, "delta", "user", "Only-new Claude evidence 62.", "first")))
    second = invoke("_mod-command", command_args="--codex-alias codexy")[-1]
    assert (second["alias"], second["thread_id"]) == ("codexy", thread_id)
    before = len(endpoint.received)
    # This alias exists only in this test shell. The program never tries to resolve it as an executable.
    pasted = root / "terminal-paste-fixture.zsh"
    pasted.write_text('codexy resume "$1"\n')
    tui(["/bin/zsh", "-f", "-c", 'alias codexy=codex; source "$1" "$2"', "fixture", str(pasted), thread_id],
        other_cwd, env, "Synthetic follow-up in the linked destination.", endpoint, choose_session_directory=True)
    last = json.dumps(endpoint.received[before])
    assert last.count("Only-new Claude evidence 62.") == 1 and last.count("Fixture branch decision 1.") == 1
    assert "Synthetic native Codex decision 41." in last
    assert invoke("_mod-command")[-1]["alias"] == "codexy"
    before = len(endpoint.received)
    terminal = tui([str(launcher), "--from-claude", source_id, "--summarize"], cwd, fixture_env,
                   "Synthetic standalone continuation after native resume.", endpoint)
    plain = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", terminal)
    assert "Initial summary skipped" in plain
    assert len(endpoint.received) == before + 1 and "Synthetic standalone continuation" in json.dumps(endpoint.received[-1])
    after_summary = json.loads(bind_file.read_bytes())
    assert "restore_permissions" not in after_summary and after_summary["native_permissions"] == ":workspace"
    assert invoke("_mod-command")[-1]["thread_id"] == thread_id

    # Reproduce the pending flag from a client that failed before changing the profile.
    after_summary["restore_permissions"] = True
    codexp.h.atomic_json(bind_file, after_summary)
    assert invoke("_mod-command")[-1]["thread_id"] == thread_id
    assert "restore_permissions" not in json.loads(bind_file.read_bytes())
    saved = bind_file.read_bytes()
    with source.open("ab") as out:
        out.write(line(row(source_id, "after-active", "user", "Post-conflict Claude decision 94.", "delta")))
    endpoint.hold_request = threading.Event()
    endpoint.request_held = threading.Event()
    with codexp.AppServer(executable, other_cwd, env, use_daemon=True) as server:
        request = server.request("turn/start", {"threadId": thread_id,
                                 "input": [{"type": "text", "text": "Synthetic in-flight turn 88."}]})
        deadline = time.monotonic() + 10
        try:
            assert endpoint.request_held.wait(5)
            while time.monotonic() < deadline:
                status = server.request("thread/read", {"threadId": thread_id})["thread"]["status"]["type"]
                if status == "active":
                    break
                time.sleep(.05)
            assert status == "active"
            invoke("_mod-command", error="after its turn finishes")
            invoke("_mod-return", error="after its turn finishes")
            assert bind_file.read_bytes() == saved
        finally:
            endpoint.hold_request.set()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            page = server.request("thread/turns/list", {"threadId": thread_id, "limit": 1,
                                  "sortDirection": "desc", "itemsView": "full"})
            turns = page["data"]
            if turns and turns[0]["id"] == request["turn"]["id"] and turns[0]["status"] == "completed":
                break
            time.sleep(.05)
        else:
            raise AssertionError("The in-flight fixture turn did not complete after release")
    assert invoke("_mod-command")[-1]["thread_id"] == thread_id
    assert bind_file.read_bytes() != saved
    return {"native_resume_in_another_directory": True, "native_shell_alias": True,
            "preparation_requested_no_inference": True, "destination_verified_before_opening": True,
            "preserved_prior_turn_and_increment": True, "return_prepared_on_demand": True,
            "lookup_survives_cache_rename": True, "active_turn_preserved": True,
            "standalone_summary_preserves_native_link": True, "shared_permission_recovery": True}


def run(binary):
    tmp_base = "/private/tmp" if sys.platform == "darwin" else None
    with (tempfile.TemporaryDirectory(prefix="codexp-native-", dir=tmp_base) as directory,
          ThreadingHTTPServer(("127.0.0.1", 0), FixtureProvider) as endpoint):
        endpoint.received = []
        server_thread = threading.Thread(target=endpoint.serve_forever, daemon=True)
        server_thread.start()
        root = Path(directory).resolve()
        env, cwd, native = native_environment(root, binary, endpoint.server_port)
        try:
            version = subprocess.check_output([binary, "--version"], env=env, cwd=cwd,
                                              text=True, timeout=10).strip()
            with codexp.AppServer(binary, cwd, env) as server:
                thread = server.request("thread/start", {"cwd": str(cwd)})["thread"]["id"]
                server.request("thread/inject_items", {"threadId": thread, "items": [
                    codexp.item("assistant", "[fixture] selected-origin-7b6f")]})
                blob = server.request("thread/items/list", {"threadId": thread})
                api_lists_injected = "selected-origin-7b6f" in json.dumps(blob)
            with codexp.AppServer(binary, cwd, env) as server:
                assert server.request("thread/resume", {"threadId": thread, "excludeTurns": True})["thread"]["id"] == thread
                complete_turn(server, thread, "New fixture requirement uses a stable order.")
            request = json.dumps(endpoint.received[0])
            assert "selected-origin-7b6f" in request
            with codexp.AppServer(binary, cwd, env) as server:
                items, checkpoint = bridge.collect(server, thread, {})
            assert any("stable order" in item.get("text", "") for item in items)
            assert checkpoint and list(native.iterdir())
            return {"version": version, "native_start_resume": True, "native_provider_request_verified": True,
                    "native_reverse_read": True, "model": "local fixture",
                    "items_list_exposes_raw_injection": api_lists_injected,
                    "round_trips": installed_round_trips(root, env, cwd, endpoint),
                    "direct_mod": direct_mod_round_trips(root, env, cwd, endpoint)}
        finally:
            endpoint.shutdown()
            server_thread.join(timeout=3)
            if (native / "app-server-control" / "app-server-control.sock").is_socket():
                assert native.is_relative_to(root)
                subprocess.run([binary, "app-server", "daemon", "stop"], env=env, cwd=cwd,
                               timeout=15, capture_output=True)


if __name__ == "__main__":
    executable = shutil.which("codex")
    if not executable:
        raise SystemExit("Native Codex CLI unavailable.")
    print(json.dumps(run(executable)))
