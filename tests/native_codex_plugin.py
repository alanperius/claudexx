"""Opt-in Codex plugin acceptance with normal hook trust and an isolated provider."""

import argparse
import errno
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import uuid

from native_codex import FixtureProvider, ThreadingHTTPServer, native_environment
from codexp_cli import bridge, codexp, history, platform_paths
from codexp_cli.provenance import CLAUDE_EVIDENCE
from test_overnight import row, line


class Terminal:
    def __init__(self, binary, thread, cwd, env):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(cwd)
            os.execve(binary, [binary, "resume", thread, "--no-alt-screen"], env)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 132, 0, 0))
        self.output = bytearray()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        try:
            self.send(b"/exit\r")
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                if os.waitpid(self.pid, os.WNOHANG)[0]:
                    return
                self.drain()
            os.killpg(self.pid, signal.SIGKILL)
            os.waitpid(self.pid, 0)
        except ProcessLookupError:
            os.waitpid(self.pid, 0)
        finally:
            os.close(self.fd)

    def drain(self):
        if select.select([self.fd], [], [], .08)[0]:
            try:
                self.output.extend(os.read(self.fd, 32_768))
            except OSError as exc:
                if exc.errno != errno.EIO:
                    raise

    def wait(self, marker, *, after=0, timeout=16):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.drain()
            if marker in self.output[after:]:
                return
        tail = re.sub(rb"\x1b\[[0-?]*[ -/]*[@-~]", b"", self.output[-3300:])
        raise AssertionError(f"TUI did not show {marker!r}: {tail.decode(errors='replace')}")

    def send(self, value):
        os.write(self.fd, value)

    def prompt(self, text):
        self.send(b"\x1b[200~" + text.encode() + b"\x1b[201~\r")


def check_context(body, source, versions, marker, question):
    """Distinguish retained guidance from the assistant's single quoted excerpt."""
    items = body["input"]
    messages = []
    for index, item in enumerate(items):
        if item.get("type") == "message":
            content = item["content"]
            text = content if isinstance(content, str) else "".join(part.get("text", "") for part in content)
            messages.append((index, item["role"], text))
    prompt, = [index for index, role, text in messages if role == "user" and text == question]
    excerpt, = [index for index, role, text in messages
                if role == "assistant" and text.startswith(CLAUDE_EVIDENCE) and text.count(marker) == 1]
    assert excerpt < prompt
    for version in versions:
        heading = f"Instruções de continuidade codexp v{version} para a sessão Claude Code {source}."
        reference, = [index for index, role, text in messages
                      if role == "developer" and text.count(heading) == 1 and text.count("$to-claude") == 1]
        assert reference < prompt
        if version == codexp.INSTRUCTIONS_VERSION:
            assert "codexp:claude-evidence" in json.dumps(items[reference])
    assert json.dumps(body).count("$to-claude") == len(versions)


def digest(path):
    content = sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            content.update(chunk)
    return content.hexdigest()


def run(binary, baseline=None, *, baseline_requires_challenge=False):
    tmp_base = "/private/tmp" if sys.platform == "darwin" else None
    with (tempfile.TemporaryDirectory(prefix="clx-native-plugin-", dir=tmp_base) as name,
          ThreadingHTTPServer(("127.0.0.1", 0), FixtureProvider) as provider):
        provider.received = []
        worker = threading.Thread(target=provider.serve_forever, daemon=True)
        worker.start()
        root = Path(name).resolve()
        env, cwd, native = native_environment(root, binary, provider.server_port)
        try:
            return round_trip(root, env, cwd, binary, provider, baseline,
                              baseline_requires_challenge=baseline_requires_challenge)
        finally:
            if (native / "app-server-control" / "app-server-control.sock").is_socket():
                subprocess.run([binary, "app-server", "daemon", "stop"], env=env, cwd=cwd,
                               timeout=15, capture_output=True)
            provider.shutdown()
            worker.join(timeout=3)


def round_trip(root, env, cwd, binary, provider, baseline, *, baseline_requires_challenge):
    repository = Path(__file__).resolve().parents[1]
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
    claude_env = {**env, "CLAUDE_CONFIG_DIR": str(profile)}
    launcher = source_package / "plugins" / "claudexx" / "bin" / "codexp"

    def claude_hook(action, *, executable=launcher, **event):
        done = subprocess.run([executable, action], env=claude_env, cwd=cwd, timeout=15, check=True,
                              text=True, capture_output=True, input=json.dumps({
                                  "session_id": source, "transcript_path": str(transcript), **event}))
        return [json.loads(entry) for entry in done.stdout.splitlines()]

    def install(*args):
        subprocess.run([binary, "plugin", *args], env=env, cwd=cwd, capture_output=True, check=True, timeout=15)

    install("marketplace", "add", str(source_package))
    install("add", "claudexx@claudexx-local")
    binding = platform_paths.profile_state(Path(env["CODEXP_HOME"]), profile) / "sessions" / source / "binding.json"
    archive = binding.with_name("history.sqlite3")
    original = claude_hook("_mod-command", executable=baseline or launcher,
                           command_args="--claude-alias fixture-claude")[-1]
    thread = original["thread_id"]
    assert thread != source and not provider.received
    versions = {codexp.INSTRUCTIONS_VERSION}
    if baseline:
        before = json.loads(binding.read_bytes())
        archive_hash = digest(archive)
        if before["instructions_version"] == 2:
            assert not before.get("origin_profile")
            subprocess.run([launcher, "--profile-dir", profile, "--resume-codex", thread, "--refresh-context"],
                           env=claude_env, cwd=cwd, timeout=15, check=True, capture_output=True)
            refreshed = json.loads(binding.read_bytes())
            assert refreshed["instructions_version"] == codexp.INSTRUCTIONS_VERSION
            assert refreshed["delivered"] == before["delivered"]
        else:
            assert before["instructions_version"] in (3, codexp.INSTRUCTIONS_VERSION)
            versions.add(before["instructions_version"])
            assert before["origin_profile"] == str(profile)
        upgraded = claude_hook("_mod-command", command_args="--no-copy")[-1]
        after = json.loads(binding.read_bytes())
        assert upgraded["thread_id"] == thread and after["instructions_version"] == codexp.INSTRUCTIONS_VERSION
        assert after["origin_profile"] == str(profile)
        for key in ("thread_id", "injected", "delivered", "source_snapshot", "return_pending", "claude_command"):
            assert before.get(key) == after.get(key), key
        assert digest(archive) == archive_hash and not provider.received
    # Keep optional background title generation out of the model-request counter.
    with codexp.AppServer(binary, cwd, env) as server:
        server.request("thread/name/set", {"threadId": thread, "name": "Claudexx synthetic fixture"})
    marker = "color-" + uuid.uuid4().hex[:12]
    with Terminal(binary, thread, cwd, env) as tui:
        tui.wait(b"1 hook is new or changed")
        tui.wait(b"id=startup/hooks")
        # Only the single known fixture hook exists in this new Codex home. Use native review controls.
        tui.send(b"\x1b[B\r")
        tui.wait(b"state=idle:app=codex")
        screen_offset = len(tui.output)
        project_question = "What project code did we agree on in Claude?"
        tui.prompt(project_question)
        tui.wait(b"state=done:app=codex", after=screen_offset)
        first_request, = provider.received
        check_context(first_request, source, versions, origin_marker, project_question)
        first_request = json.dumps(first_request)
        assert origin_marker not in project_question and first_request.count(origin_marker) == 1
        assert delta_marker not in first_request and marker not in first_request
        screen_offset = len(tui.output)
        tui.prompt(f"New color code: {marker}.")
        tui.wait(b"state=done:app=codex", after=screen_offset)
        after_codex = len(provider.received)
        matching = [json.dumps(body) for body in provider.received
                    if marker in json.dumps(body) and origin_marker in json.dumps(body)]
        assert len(matching) == 1 and "--claude-alias" not in matching[0], after_codex
        check_context(json.loads(matching[0]), source, versions, origin_marker, project_question)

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
        assert len(provider.received) == after_codex, [
            str(body.get("input", ""))[-750:] for body in provider.received[after_codex:]]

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
        if baseline:
            screen_offset = len(tui.output)
            tui.prompt("$to-claude")
            tui.wait(b"$claudexx:to-claude", after=screen_offset)
            tui.send(b"\r")
            tui.wait(command.encode(), after=screen_offset)
            tui.wait(b"state=done:app=codex", after=screen_offset)
            assert len(provider.received) == after_codex + 2
    if baseline:
        pending = json.loads(binding.read_bytes())["return_pending"]["receipt"]
        archive_hash = digest(archive)
        installed_state = binding.read_bytes()
        previous_package = root / "Previous Claudexx marketplace fixture"
        shutil.copytree(repository / ".agents", previous_package / ".agents")
        shutil.copytree(baseline.parent.parent, previous_package / "plugins" / "claudexx",
                        ignore=shutil.ignore_patterns("__pycache__"))
        for marketplace in (previous_package, source_package):
            install("remove", "claudexx@claudexx-local")
            install("marketplace", "remove", "claudexx-local")
            install("marketplace", "add", str(marketplace))
            install("add", "claudexx@claudexx-local")
            version = (marketplace / "plugins/claudexx/codexp_cli/VERSION").read_text().strip()
            cache = Path(env["CODEX_HOME"]) / "plugins/cache/claudexx-local/claudexx" / version
            assert digest(cache / "codexp_cli/VERSION") == digest(marketplace / "plugins/claudexx/codexp_cli/VERSION")
            assert digest(archive) == archive_hash and binding.read_bytes() == installed_state
        review_id = str(uuid.uuid4())
        attached = claude_hook("_plugin-return-hook", executable=baseline, hook_event_name="UserPromptSubmit",
                               prompt_id=review_id, prompt=bridge.prompt(source, pending))[-1]
        evidence = attached["hookSpecificOutput"]["additionalContext"]
        assert "Normal isolated request after the corrupt binding." in evidence
        response = bridge.review_marker(pending)
        if baseline_requires_challenge:
            response, = re.findall(r"\[codexp:return-review\] [0-9a-f-]{36} [0-9a-f]{32}", evidence)
        claude_hook("_plugin-return-stop", executable=baseline, hook_event_name="Stop",
                    prompt_id=review_id, last_assistant_message=response)
        recovered = json.loads(binding.read_bytes())
        assert recovered["return_checkpoint"]["last_receipt"] == pending and not recovered.get("return_pending")
        assert claude_hook("_mod-command", executable=baseline, command_args="--no-copy")[-1]["thread_id"] == thread
        assert claude_hook("_mod-command", command_args="--no-copy")[-1]["thread_id"] == thread
        final = json.loads(binding.read_bytes())
        assert final["return_checkpoint"] == recovered["return_checkpoint"]
        assert final["delivered"] == recovered["delivered"] and digest(archive) == archive_hash
        assert len(provider.received) == after_codex + 2
    return {"native_codex": True, "plugin_installed_and_trusted": True, "model_requests_for_transfer": 0,
            "exact_clipboard": True, "return_through_claude_hooks": "simulated", "same_thread_increment": True,
            "corrupt_link_stops_before_provider": True, "ordinary_prompt_remains_usable": True,
            "older_plugin_roundtrip_and_reinstall": bool(baseline)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    previous = parser.add_mutually_exclusive_group()
    previous.add_argument("--beta6", type=Path, help="Disposable snapshot of the reviewed 0.2.0-beta.6 plugin")
    previous.add_argument("--beta1", type=Path, help="Disposable snapshot of the reviewed 0.3.0-beta.1 plugin")
    previous.add_argument("--beta2", type=Path, help="Disposable snapshot of the reviewed 0.3.0-beta.2 plugin")
    previous.add_argument("--beta3", type=Path, help="Disposable snapshot of the reviewed 0.3.0-beta.3 plugin")
    previous.add_argument("--beta4", type=Path, help="Disposable snapshot of the released 0.3.0-beta.4 plugin")
    args = parser.parse_args()
    baseline = None
    if args.beta6:
        selected, expected = args.beta6, "0.2.0-beta.6"
    elif args.beta1:
        selected, expected = args.beta1, "0.3.0-beta.1"
    elif args.beta2:
        selected, expected = args.beta2, "0.3.0-beta.2"
    elif args.beta3:
        selected, expected = args.beta3, "0.3.0-beta.3"
    else:
        selected, expected = args.beta4, "0.3.0-beta.4"
    if selected:
        root = selected.resolve(strict=True)
        if (root / "codexp_cli" / "VERSION").read_text().strip() != expected:
            parser.error(f"The previous plugin must be a disposable {expected} snapshot")
        baseline = root / "bin" / "codexp"
    executable = shutil.which("codex")
    if not executable:
        raise SystemExit("Native Codex CLI unavailable.")
    print(json.dumps(run(executable, baseline, baseline_requires_challenge=args.beta4 is not None)))
