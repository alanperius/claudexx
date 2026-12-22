"""Exercise the installed launchers while the ordinary Codex terminal uses the fixture daemon."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid

import cache_route
import observer
from codexp_cli import bridge, codexp, history, platform_paths
from native_codex import ThreadingHTTPServer, native_environment
from native_codex_plugin import Terminal, digest
from test_overnight import row, line


def exercise(root, env, cwd, binary, provider, endpoint, daemon):
    repository = Path("/repo")
    baseline = Path("/beta4/plugins/claudexx/bin/codexp")
    source_package = root / "Claudexx marketplace fixture"
    shutil.copytree(repository / ".agents", source_package / ".agents")
    shutil.copytree(repository / "plugins" / "claudexx", source_package / "plugins" / "claudexx",
                    ignore=shutil.ignore_patterns("__pycache__"))
    profile = root / "isolated claude fixture"
    directory = profile / "projects" / "-workspace"
    directory.mkdir(parents=True)
    source = str(uuid.uuid4())
    transcript = directory / (source + ".jsonl")
    origin_marker = "project-" + uuid.uuid4().hex[:12]
    delta_marker = "city-" + uuid.uuid4().hex[:12]
    transcript.write_bytes(line(row(source, "start", "user", f"Project code: {origin_marker}.", cwd=str(cwd))))
    copy_path = Path(env["FIXTURE_CLIPBOARD"])
    claude_env = {**env, "CLAUDE_CONFIG_DIR": str(profile)}
    previous_package = root / "Previous Claudexx marketplace fixture"
    shutil.copytree(Path("/beta4/.agents"), previous_package / ".agents")
    shutil.copytree(baseline.parent.parent, previous_package / "plugins" / "claudexx",
                    ignore=shutil.ignore_patterns("__pycache__"))
    home = Path(env["CODEX_HOME"])

    routes = []

    def listing():
        active = routes[-1]
        entry = subprocess.run([binary, "plugin", "list", "--json", "--marketplace", "claudexx-local"],
                               env=env, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                               check=True, timeout=15)
        assert len(entry.stdout) <= 65536
        active.listing(entry.stdout)
        assert observer.endpoint_identity(home) == endpoint

    def launch(*args, **kwargs):
        active = routes[-1]
        command = [active.executable, *args]
        active.label(home, command)
        assert observer.endpoint_identity(home) == endpoint
        result = subprocess.run(command, env=claude_env, cwd=cwd, timeout=15, check=True,
                                capture_output=True, **kwargs)
        active.check(home, command[0])
        assert observer.endpoint_identity(home) == endpoint
        return result

    def claude_hook(action, **event):
        assert "executable" not in event
        done = launch(action, text=True, input=json.dumps({
            "session_id": source, "transcript_path": str(transcript), **event}))
        return [json.loads(entry) for entry in done.stdout.splitlines()]

    def install(*args):
        subprocess.run([binary, "plugin", *args], env=env, cwd=cwd, capture_output=True, check=True, timeout=15)

    def switch(marketplace, *, first=False):
        assert first == (len(routes) == 0)
        if not first:
            listing()
            install("remove", "claudexx@claudexx-local")
            install("marketplace", "remove", "claudexx-local")
        install("marketplace", "add", str(marketplace))
        install("add", "claudexx@claudexx-local")
        version = (marketplace / "plugins/claudexx/codexp_cli/VERSION").read_text().strip()
        cache = home / "plugins/cache/claudexx-local/claudexx" / version
        routes.append(cache_route.Route(home, len(routes), observer.attest))
        listing()
        assert routes[-1].executable == cache / "bin/codexp"
        print("active-" + str(len(routes)), flush=True)
        assert digest(cache / "codexp_cli/VERSION") == digest(marketplace / "plugins/claudexx/codexp_cli/VERSION")

    switch(previous_package, first=True)
    binding = platform_paths.profile_state(Path(env["CODEXP_HOME"]), profile) / "sessions" / source / "binding.json"
    archive = binding.with_name("history.sqlite3")
    original = claude_hook("_mod-command", command_args="--claude-alias fixture-claude")[-1]
    thread = original["thread_id"]
    assert thread != source and not provider.received
    identity = observer.check_thread(binary, cwd, env, endpoint, thread)
    initial_binding = binding.read_bytes()
    before = json.loads(initial_binding)
    archive_hash = digest(archive)
    switch(source_package)
    assert binding.read_bytes() == initial_binding and digest(archive) == archive_hash
    if before["instructions_version"] == 2:
        assert not before.get("origin_profile")
        launch("--profile-dir", profile, "--resume-codex", thread, "--refresh-context",
               stdin=subprocess.DEVNULL)
        refreshed = json.loads(binding.read_bytes())
        assert refreshed["instructions_version"] == codexp.INSTRUCTIONS_VERSION
        assert refreshed["delivered"] == before["delivered"]
    else:
        assert before["instructions_version"] == codexp.INSTRUCTIONS_VERSION
        assert before["origin_profile"] == str(profile)
    upgraded = claude_hook("_mod-command", command_args="--no-copy")[-1]
    after = json.loads(binding.read_bytes())
    assert upgraded["thread_id"] == thread and after["instructions_version"] == codexp.INSTRUCTIONS_VERSION
    assert after["origin_profile"] == str(profile)
    for key in ("thread_id", "injected", "delivered", "source_snapshot", "return_pending", "claude_command"):
        assert before.get(key) == after.get(key), key
    assert digest(archive) == archive_hash and not provider.received
    print("phase4-upgrade-preserved", flush=True)
    # Keep optional background title generation out of the model-request counter.
    with codexp.AppServer(binary, cwd, env, use_daemon=True) as server:
        assert server.web_socket is not None and observer.check_peer(server.web_socket.socket) == identity[0]
        server.request("thread/name/set", {"threadId": thread, "name": "Claudexx synthetic fixture"})
    marker = "color-" + uuid.uuid4().hex[:12]
    assert observer.check_thread(binary, cwd, env, endpoint, thread) == identity
    routes[-1].check(home, routes[-1].executable)
    with Terminal(binary, thread, cwd, env) as tui:
        tui.wait(b"1 hook is new or changed")
        tui.wait(b"id=startup/hooks")
        # Only the single known fixture hook exists in this new Codex home. Use native review controls.
        tui.send(b"\x1b[B\r")
        tui.wait(b"state=idle:app=codex")
        screen_offset = len(tui.output)
        project_question = "What is the project code? Code only. No tools."
        tui.prompt(project_question)
        tui.wait(b"state=done:app=codex", after=screen_offset)
        first_request = json.dumps(provider.received[-1])
        assert origin_marker not in project_question and first_request.count(origin_marker) == 1
        assert delta_marker not in first_request and marker not in first_request
        screen_offset = len(tui.output)
        tui.prompt(f"New color code: {marker}.")
        tui.wait(b"state=done:app=codex", after=screen_offset)
        after_codex = len(provider.received)
        assert after_codex == 2
        print("first-two-requests", flush=True)
        matching = [json.dumps(body) for body in provider.received
                    if marker in json.dumps(body) and origin_marker in json.dumps(body)]
        assert len(matching) == 1 and "--claude-alias" not in matching[0], after_codex
        assert matching[0].count("$to-claude") == 1
        assert matching[0].count("Instru\\u00e7\\u00f5es de continuidade codexp v3") == 1

        screen_offset = len(tui.output)
        tui.prompt("$to-claude")
        tui.wait(b"$claudexx:to-claude", after=screen_offset)
        tui.send(b"\r")
        command = f"fixture-claude --resume {source}"
        tui.wait(command.encode(), after=screen_offset)
        tui.wait(b"state=done:app=codex", after=screen_offset)
        assert b"Hook stopped" in tui.output[screen_offset:]
        assert b"Status: Ready for your next message" in tui.output[screen_offset:]
        assert b"run /to-claude" not in tui.output[screen_offset:]
        assert b"Codexp return receipt" not in tui.output[screen_offset:]
        assert copy_path.read_text() == command
        assert len(provider.received) == after_codex

        # PUSH reaches the next ordinary prompt on the open Claude side, before any PULL or resume.
        attached = claude_hook("_plugin-return-hook", hook_event_name="UserPromptSubmit", prompt="What changed?")[-1]
        evidence = attached["hookSpecificOutput"]["additionalContext"]
        assert evidence.count(marker) == 1 and "$claudexx:to-claude" not in evidence
        original_receipt = json.loads(binding.read_bytes())["return_pending"]["receipt"]
        ready = claude_hook("_mod-return", command_args="")[-1]
        assert ready["current_session"] and ready["delivery_uncertain"] and ready["record_count"] == 0
        screen_offset = len(tui.output)
        tui.prompt("$to-claude")
        tui.wait(b"$claudexx:to-claude", after=screen_offset)
        tui.send(b"\r")
        tui.wait(b"Previous delivery unconfirmed", after=screen_offset)
        tui.wait(b"state=done:app=codex", after=screen_offset)
        repeated = json.loads(binding.read_bytes())
        assert repeated["return_pending"]["receipt"] == repeated["next_prompt_receipt"] == original_receipt
        assert len(provider.received) == after_codex
        # A resumed tab preserves the receipt without replaying what was already offered.
        assert not claude_hook("_plugin-return-hook", hook_event_name="SessionStart", source="resume")
        assert not claude_hook("_plugin-return-hook", hook_event_name="UserPromptSubmit", prompt="What changed?")
        assert origin_marker not in evidence and delta_marker not in evidence
        assert "[codexp:return-review]" not in evidence
        assert not claude_hook("_plugin-return-hook", hook_event_name="UserPromptSubmit", prompt="What changed?")
        # Receipt acknowledgement is tested through explicit recovery, with the original prompt ID.
        review_id = str(uuid.uuid4())
        recovery = claude_hook("_plugin-return-hook", hook_event_name="UserPromptSubmit", prompt_id=review_id,
                               prompt=bridge.prompt(source, original_receipt))[-1]["hookSpecificOutput"]["additionalContext"]
        response, = re.findall(r"\[codexp:return-review\] [0-9a-f-]{36} [0-9a-f]{32}", recovery)
        claude_hook("_plugin-return-stop", hook_event_name="Stop", prompt_id=review_id, last_assistant_message=response)
        assert not claude_hook("_plugin-return-hook", hook_event_name="SessionStart", source="resume")
        assert len(provider.received) == after_codex

        with transcript.open("ab") as out:
            out.write(line(row(source, "only-new", "user", f"City code: {delta_marker}.", "start")))
        assert claude_hook("_mod-command", command_args="--no-copy")[-1]["thread_id"] == thread
        assert len(provider.received) == after_codex
        screen_offset = len(tui.output)
        recovery_question = "What is the new city code? Code only. No tools."
        tui.prompt(recovery_question)
        tui.wait(b"state=done:app=codex", after=screen_offset)
        print("incremental-turn-complete", flush=True)
        model_input = json.dumps(provider.received[-1])
        assert len(provider.received) == after_codex + 1 and model_input.count(delta_marker) == 1
        assert delta_marker not in json.dumps(provider.received[-2]) and delta_marker not in recovery_question
        assert model_input.count(marker) == 1 and model_input.count(origin_marker) == 1

        # A corrupt fixture binding must still stop this exact request, leaving normal requests alone.
        good_binding = json.loads(binding.read_bytes())
        history.atomic_json(binding, [])
        screen_offset = len(tui.output)
        tui.prompt("$to-claude")
        tui.wait(b"$claudexx:to-claude", after=screen_offset)
        tui.send(b"\r")
        tui.wait(b"No unique Claude link", after=screen_offset)
        tui.wait(b"state=done:app=codex", after=screen_offset)
        assert copy_path.read_text() == command and len(provider.received) == after_codex + 1
        screen_offset = len(tui.output)
        tui.prompt("Normal isolated request after the corrupt binding.")
        tui.wait(b"state=done:app=codex", after=screen_offset)
        assert len(provider.received) == after_codex + 2
        history.atomic_json(binding, good_binding)
        screen_offset = len(tui.output)
        tui.prompt("$to-claude")
        tui.wait(b"$claudexx:to-claude", after=screen_offset)
        tui.send(b"\r")
        tui.wait(command.encode(), after=screen_offset)
        tui.wait(b"state=done:app=codex", after=screen_offset)
        assert len(provider.received) == after_codex + 2
    routes[-1].check(home, routes[-1].executable)
    try:
        os.waitpid(tui.pid, os.WNOHANG)
    except ChildProcessError:
        pass
    else:
        raise AssertionError("Terminal exit was not confirmed.")
    assert observer.check_thread(binary, cwd, env, endpoint, thread) == identity
    print("managed-terminal-complete", flush=True)
    pending = json.loads(binding.read_bytes())["return_pending"]["receipt"]
    archive_hash = digest(archive)
    installed_state = binding.read_bytes()
    initial_receipts = observer.bindings(binding, root)
    checksums = observer.history_snapshot(binding, source, thread, original_receipt, pending)
    switch(previous_package)
    assert digest(archive) == archive_hash and binding.read_bytes() == installed_state
    assert observer.bindings(binding, root) == initial_receipts
    assert observer.check_thread(binary, cwd, env, endpoint, thread) == identity
    review_id = str(uuid.uuid4())
    attached = claude_hook("_plugin-return-hook", hook_event_name="UserPromptSubmit",
                           prompt_id=review_id, prompt=bridge.prompt(source, pending))[-1]
    evidence = attached["hookSpecificOutput"]["additionalContext"]
    assert "Normal isolated request after the corrupt binding." in evidence
    response, = re.findall(r"\[codexp:return-review\] [0-9a-f-]{36} [0-9a-f]{32}", evidence)
    claude_hook("_plugin-return-stop", hook_event_name="Stop",
                prompt_id=review_id, last_assistant_message=response)
    recovered = json.loads(binding.read_bytes())
    assert recovered["return_checkpoint"]["last_receipt"] == pending and not recovered.get("return_pending")
    assert claude_hook("_mod-command", command_args="--no-copy")[-1]["thread_id"] == thread
    rollback_binding = binding.read_bytes()
    post_ack = json.loads(rollback_binding)
    assert post_ack["thread_id"] == thread and not post_ack.get("return_pending")
    assert post_ack["return_checkpoint"] == recovered["return_checkpoint"]
    assert post_ack["delivered"] == recovered["delivered"] and digest(archive) == archive_hash
    assert observer.check_thread(binary, cwd, env, endpoint, thread) == identity
    print("beta4-ack-and-push", flush=True)
    saved_receipts = observer.bindings(binding, root)
    assert all(saved_receipts[k] == v for k, v in initial_receipts.items() if k.endswith(".return-delta.json"))
    assert observer.history_snapshot(binding, source, thread, original_receipt, pending) == checksums
    switch(source_package)
    assert binding.read_bytes() == rollback_binding and digest(archive) == archive_hash
    assert observer.bindings(binding, root) == saved_receipts
    assert claude_hook("_mod-command", command_args="--no-copy")[-1]["thread_id"] == thread
    final = json.loads(binding.read_bytes())
    assert final["thread_id"] == thread and not final.get("return_pending")
    assert final["return_checkpoint"] == recovered["return_checkpoint"]
    assert final["delivered"] == recovered["delivered"] and digest(archive) == archive_hash
    assert len(provider.received) == after_codex + 2
    listing()
    assert observer.check_thread(binary, cwd, env, endpoint, thread) == identity
    assert observer.history_snapshot(binding, source, thread, original_receipt, pending) == checksums
    assert tuple(r.version for r in routes) == cache_route.ORDER
    assert [r.listings for r in routes] == [2] * 4
    assert routes[0].actions == ["push"]
    actions = ["push", "receipt-hook", "pull", *(["receipt-hook"] * 4), "stop-hook", "receipt-hook", "push"]
    assert routes[1].actions in (actions, ["refresh", *actions])
    assert routes[2].actions == ["receipt-hook", "stop-hook", "push"]
    assert routes[3].actions == ["push"]
    print("same-thread-and-rollout-reinstalled", flush=True)

    observer.verify_origins(provider, daemon, env[observer.VARIABLE])
    print("first-four-managed-requests", flush=True)

    # Reopen the same installation. Compare it with the identity pinned before this terminal.
    original_route = routes[-1]
    routes.append(cache_route.Route(home, 3, observer.attest))
    assert routes[-1].fingerprint == original_route.fingerprint
    listing()
    previous_turns = {record["turn"] for key in (original_receipt, pending)
                      for record in bridge.archived_packet(binding.parent, source, key)["records"]}
    assert previous_turns
    prompt = "Reinstalled probe " + uuid.uuid4().hex[:12]
    context = (origin_marker, delta_marker, marker)
    copy_path.write_text("pending-copy", encoding="ascii")
    with Terminal(binary, thread, cwd, env) as reopened:
        # No trust changes on this second tab. A new review prompt leaves the result incomplete.
        reopened.wait(b"state=idle:app=codex")
        assert b"id=startup/hooks" not in reopened.output and b"hook is new or changed" not in reopened.output
        assert observer.check_thread(binary, cwd, env, endpoint, thread) == identity
        assert len(provider.received) == 4 and copy_path.read_bytes() == b"pending-copy"
        print("reopened-ready", flush=True)
        offset = len(reopened.output)
        reopened.prompt(prompt)
        reopened.wait(b"state=done:app=codex", after=offset)
        observer.verify_resumed_request(provider, daemon, prompt, context)
        assert json.loads(binding.read_bytes())["return_checkpoint"] == final["return_checkpoint"]
        assert copy_path.read_bytes() == b"pending-copy"
        print("reopened-managed-turn", flush=True)
        offset = len(reopened.output)
        reopened.prompt("$to-claude")
        reopened.wait(b"$claudexx:to-claude", after=offset)
        offset = len(reopened.output)
        reopened.send(b"\r")
        reopened.wait(command.encode(), after=offset)
        reopened.wait(b"state=done:app=codex", after=offset)
        assert b"Hook stopped" in reopened.output[offset:]
        assert copy_path.read_text() == command
        observer.verify_resumed_request(provider, daemon, prompt, context)
        print("reopened-shortcut", flush=True)
    try:
        os.waitpid(reopened.pid, os.WNOHANG)
    except ChildProcessError:
        pass
    else:
        raise AssertionError("Reopened terminal exit unverified.")
    assert observer.check_thread(binary, cwd, env, endpoint, thread) == identity
    original_route.check(home, routes[-1].executable)
    state = json.loads(binding.read_bytes())
    new = state["return_pending"]["receipt"]
    assert new not in (original_receipt, pending) and state["thread_id"] == thread
    assert new == state["next_prompt_receipt"] == state["resume_receipt"]
    assert state["return_checkpoint"] == final["return_checkpoint"]
    packet = bridge.archived_packet(binding.parent, source, new)
    assert packet == bridge.packet(binding.parent, source, new)
    observer.verify_delta(packet, source, thread, new, prompt, previous_turns)
    assert observer.history_snapshot(binding, source, thread, original_receipt, pending) == checksums
    print("reopened-new-record-only", flush=True)

    request_id = str(uuid.uuid4())
    offered, = claude_hook("_plugin-return-hook", hook_event_name="UserPromptSubmit",
                           prompt_id=request_id, prompt=bridge.prompt(source, new))
    preview = offered["hookSpecificOutput"]["additionalContext"]
    assert preview.count(prompt) == 1 and all(item not in preview for item in context)
    assert "Normal isolated request after the corrupt binding." not in preview
    response, = re.findall(r"\[codexp:return-review\] [0-9a-f-]{36} [0-9a-f]{32}", preview)
    assert response.startswith(bridge.review_marker(new) + " ")
    attempted = json.loads(binding.read_bytes())
    assert attempted["return_checkpoint"] == final["return_checkpoint"]
    attempt = attempted["return_attempt"]
    assert attempt["receipt"] == new and attempt["after"] == pending
    assert attempt["prompt"] == request_id and attempt["checksum"] == packet["checksum"]
    claude_hook("_plugin-return-stop", hook_event_name="Stop",
                prompt_id=request_id, last_assistant_message=response)
    confirmed = json.loads(binding.read_bytes())
    assert confirmed["return_checkpoint"]["last_receipt"] == new
    assert confirmed["return_checkpoint"]["anchor"] == state["return_pending"]["anchor"]
    assert not confirmed.get("return_pending") and not confirmed.get("return_attempt")
    assert not claude_hook("_plugin-return-hook", hook_event_name="UserPromptSubmit", prompt="Anything else?")
    assert json.loads(binding.read_bytes()) == confirmed
    assert observer.history_snapshot(binding, source, thread, original_receipt, pending) == checksums
    assert bridge.archived_packet(binding.parent, source, new) == packet
    assert digest(archive) == archive_hash and confirmed["thread_id"] == thread
    assert observer.check_thread(binary, cwd, env, endpoint, thread) == identity
    observer.verify_resumed_request(provider, daemon, prompt, context)
    listing()
    assert routes[-1].actions == ["receipt-hook", "stop-hook", "receipt-hook"] and routes[-1].listings == 2
    print("reopened-ack-and-no-replay", flush=True)


def run(binary, provider):
    managed, client = uuid.uuid4().hex, uuid.uuid4().hex
    assert client != managed
    provider.received, provider.route_markers = [], []
    observer.prove_embedded_control(binary, provider, client)
    provider.received.clear()
    provider.route_markers.clear()
    with tempfile.TemporaryDirectory(prefix="cx-active-") as directory:
        root = Path(directory).resolve(strict=True)
        env, cwd, home = native_environment(root, binary, provider.server_port)
        env.update({observer.VARIABLE: client, "SHELL": "/bin/bash"})
        observer.set_origin_header(home)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        if sys.platform.startswith("linux"):
            clipboard = bin_dir / "xclip"
            clipboard.write_text(
                '#!/bin/sh\n'
                'test "$1" = -selection && test "$2" = clipboard || exit 1\n'
                'case "$3" in\n'
                '  -in) exec /bin/cat > "$FIXTURE_CLIPBOARD" ;;\n'
                '  -out) exec /bin/cat "$FIXTURE_CLIPBOARD" ;;\n'
                '  *) exit 1 ;;\n'
                'esac\n'
            )
            env["DISPLAY"] = ":claudexx-fixture"
        else:
            clipboard = bin_dir / "pbcopy"
            clipboard.write_text('#!/bin/sh\nexec /bin/cat > "$FIXTURE_CLIPBOARD"\n')
            paste = bin_dir / "pbpaste"
            paste.write_text('#!/bin/sh\nexec /bin/cat "$FIXTURE_CLIPBOARD"\n')
            paste.chmod(0o700)
        clipboard.chmod(0o700)
        copy_path = root / "clipboard fixture"
        env.update(PATH=os.pathsep.join(map(str, (bin_dir, Path(sys.executable).parent, env["PATH"]))),
                   FIXTURE_CLIPBOARD=str(copy_path))
        with observer.managed_server(binary, cwd, {**env, observer.VARIABLE: managed}, home) as endpoint:
            assert env[observer.VARIABLE] == client and managed not in env.values()
            print("managed-started", flush=True)
            exercise(root, env, cwd, binary, provider, endpoint, managed)
        assert observer.transport.daemon_socket(home) is None
        assert len(provider.received) == 5 and provider.route_markers == [managed] * 5
        print("five-managed-requests-and-stop", flush=True)
    assert not os.path.lexists(root)


if __name__ == "__main__":
    if not __debug__ or sys.platform != "linux" or os.geteuid() != 1000 or Path.cwd() != Path("/repo"):
        raise SystemExit(2)
    if os.environ.get("TMPDIR") != "/fixture" or not Path("/diag").samefile(Path(__file__).parent):
        raise SystemExit(2)
    observer.verify_network()
    binary = shutil.which("codex")
    assert binary == "/native-codex/bin/codex"
    for folder, version in zip(("/beta4", "/repo"), cache_route.ORDER[:2]):
        observer.attest(Path(folder) / "plugins/claudexx", version)
    with ThreadingHTTPServer(("127.0.0.1", 0), observer.MarkedProvider) as provider:
        worker = threading.Thread(target=provider.serve_forever, daemon=True)
        worker.start()
        try:
            run(binary, provider)
        finally:
            provider.shutdown()
            worker.join(timeout=3)
    assert not worker.is_alive()
    print("rollback-complete", flush=True)
