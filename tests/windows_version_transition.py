"""One version transition on disposable Windows NTFS. All model responses use local providers."""
import hashlib
import json
from pathlib import Path
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from uuid import uuid4
import zipfile

from codexp_cli import bridge, codexp, transport
from codexp_cli.provenance import CLAUDE_EVIDENCE
from native_console_fixture import SEED, codex_turn, fixture_transcript, new_return
from windows_native_console import WindowsClaude, WindowsTerminal
from windows_native_roundtrip import check_fixture_hook_launcher, isolated_clipboard

PINS = {
    "beta6": ("0.3.0-beta.6", "18fe885ddfec28c526f084ab3a4bbbac7cdfd0f1c88b6e983dd0410bb0a95a59"),
    "rc": ("1.0.0-rc.1", "4ba3d901d359f655eb020091d6718c277596c22c92afaf5a359d5e60f6cf2678"),
}
MARKER = ".orphaned_at"


def require(condition, label):
    if not condition:
        raise AssertionError(label)


def inventory(root):
    require(root.resolve(strict=True) == root and root.is_dir(), "inventory-root")
    files = {}
    for path in root.rglob("*"):
        flags = getattr(path.lstat(), "st_file_attributes", 0)
        require(not path.is_symlink() and not flags & stat.FILE_ATTRIBUTE_REPARSE_POINT, "inventory-reparse")
        if path.is_file():
            files[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def package_files(root, name):
    version, digest = PINS[name]
    archive = root / "input" / f"{name}.zip"
    require(hashlib.sha256(archive.read_bytes()).hexdigest() == digest, "archive-digest")
    with zipfile.ZipFile(archive) as package:
        require(package.read("codexp_cli/VERSION").decode().strip() == version, "archive-version")
        for manifest in (".claude-plugin/plugin.json", ".codex-plugin/plugin.json"):
            require(json.loads(package.read(manifest))["version"] == version, "archive-manifest-version")
        members = package.namelist()
        require(len(members) == len(set(members)) == 32, "archive-inventory")
        return {member.filename: (hashlib.sha256(package.read(member)).hexdigest(),
                                  stat.S_IMODE(member.external_attr >> 16))
                for member in package.infolist()}


def verify_members(root, expected, *, cached=False):
    observed = inventory(root)
    extras = set(observed) - set(expected)
    require(extras <= ({MARKER} if cached else set()), "unexpected-package-member")
    for name, (digest, expected_mode) in expected.items():
        require(observed.get(name) == digest, "package-member-digest")
        file = (root / name).lstat()
        require(stat.S_ISREG(file.st_mode) and file.st_mode & stat.S_IREAD, "package-ntfs-readable")
        require(expected_mode == (0o755 if name == "bin/codexp" else 0o644), "zip-mode")
    return MARKER in extras


def run(argv, env, cwd, label):
    # Windows capture files can be visible by name while Git scans the checkout.
    temporary = Path(env["TEMP"])
    with tempfile.TemporaryFile(dir=temporary) as output, tempfile.TemporaryFile(dir=temporary) as diagnostic:
        result = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=output, stderr=diagnostic, timeout=30)
        require(result.returncode == 0, f"{label}-exit")
        output.seek(0)
        data = output.read(65_537)
    require(len(data) <= 65_536, f"{label}-output-size")
    return data


class Vendor:
    def __init__(self, kind, binary, catalog_path, workspace, env):
        self.kind = kind
        self.workspace = workspace
        self.env = env
        self.codex = kind == "codex"
        self.catalog = "claudexx-local" if self.codex else "claudexx-marketplace"
        self.id = f"claudexx@{self.catalog}"
        self.home = Path(env["CODEX_HOME" if self.codex else "CLAUDE_CONFIG_DIR"])
        self.cache = self.home / "plugins/cache" / self.catalog / "claudexx"
        self.binary = binary
        self.catalog_path = catalog_path

    def plugin(self, *args):
        return run([self.binary, "plugin", *args], self.env, self.workspace, f"{self.kind}-{'-'.join(args[:2])}")

    def activate(self, *, change_version):
        if not change_version:
            self.plugin("marketplace", "add", str(self.catalog_path))
            self.plugin("add" if self.codex else "install", self.id)
        elif self.codex:
            self.plugin("remove", self.id)
            self.plugin("add", self.id)
        else:
            self.plugin("marketplace", "update", self.catalog)
            self.plugin("update", self.id)

    def verify_active(self, name, packages):
        wanted = packages[name]
        version = PINS[name][0]
        if self.codex:
            listing = json.loads(self.plugin("list", "--json", "--marketplace", self.catalog))
            entry, = [row for row in listing["installed"] if row["pluginId"] == self.id]
            source = entry["marketplaceSource"]
            require(entry["installed"] and entry["enabled"] and source["sourceType"] == "local",
                    "codex-active-plugin")
            source_path = Path(source["source"])
        else:
            listing = json.loads(self.plugin("list", "--json"))
            entry, = [row for row in listing if row.get("id", row.get("name")) == self.id]
            settings = json.loads((self.home / "settings.json").read_text())
            require(entry.get("enabled") is True or settings["enabledPlugins"][self.id] is True,
                    "claude-active-plugin")
            metadata = json.loads((self.home / "plugins/known_marketplaces.json").read_text())[self.catalog]
            require(metadata["source"]["source"] == "directory", "claude-local-marketplace")
            source_path = Path(metadata["source"]["path"])
            require(Path(entry["installPath"]).samefile(self.cache / version), "claude-active-cache")
        require(entry["version"] == version and source_path.is_absolute()
                and source_path.resolve(strict=True).samefile(self.catalog_path), "active-version-and-source")
        package = self.cache / version
        orphaned = verify_members(package, wanted, cached=True)
        retired = {}
        for label, (old_version, _) in PINS.items():
            if label == name:
                continue
            prior = self.cache / old_version
            try:
                attributes = prior.lstat().st_file_attributes
            except FileNotFoundError:
                retired[old_version] = "not-present"
                continue
            require(not attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT, "retired-cache-reparse")
            files = inventory(prior)
            matching = sum(files.get(key) == digest for key, (digest, _) in packages[label].items())
            retired[old_version] = {"orphan_marker": MARKER in files, "matching_members": matching,
                                    "observed_files": len(files)}
        return package, {"version": version, "members": len(wanted), "active_orphan_marker": orphaned,
                         "retired": retired}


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


def current_link(server, pid, binding, sid, thread, home):
    data = json.loads(binding.read_bytes())
    assert data["thread_id"] == thread and data["uuid"] == sid
    assert transport.windows_peer.socket_peer_id(server.web_socket.socket) == pid
    live = server.request("thread/read", {"threadId": thread}, timeout=8)["thread"]
    assert live["id"] == thread and not live.get("ephemeral")
    path = live["path"]
    if path.startswith("\\\\?\\"):
        path = path[4:]
    rollout = Path(path).resolve(strict=True)
    assert rollout.is_relative_to(home.resolve(strict=True)) and thread in rollout.name
    info = rollout.lstat()
    assert info.st_nlink == 1 and stat.S_ISREG(info.st_mode) and info.st_ino
    return rollout, info.st_dev, info.st_ino


def packet_check(folder, sid, thread, receipt, prompt, prior_turn=None):
    value = bridge.archived_packet(folder, sid, receipt)
    assert value == bridge.packet(folder, sid, receipt)
    assert (value["source"], value["thread"], value["receipt"]) == (sid, thread, receipt)
    rows = value["records"]
    assert [r["kind"] for r in rows] == (["userMessage", "agentMessage"] if prior_turn is None else ["userMessage"])
    assert rows[0]["text"] == prompt
    turn, = {r["turn"] for r in rows}
    assert turn and turn != prior_turn
    return value, turn


def trial(root, work, workspace, env, claude, codex, anthropic, openai, listen, progress):
    assert __debug__ and sys.platform == "win32" and work == Path(env["CLAUDEXX_HOSTED_FIXTURE_ROOT"])
    inputs = Path(__file__).parent / "version-input"
    packages = {name: package_files(inputs, name) for name in PINS}
    assert len(set(packages["beta6"]) ^ set(packages["rc"])) == 0
    assert {k for k in packages["rc"] if packages["rc"][k] != packages["beta6"][k]} == {
        "codexp_cli/VERSION", ".claude-plugin/plugin.json", ".codex-plugin/plugin.json",
        "codexp_cli/selection.py", "codexp_cli/bridge.py", "codexp_cli/codexp.py"}
    catalog = work / "market"
    home = Path(env["CODEX_HOME"])
    profile = Path(env["CLAUDE_CONFIG_DIR"])
    vendors = [Vendor(kind, binary, catalog, workspace, env)
               for kind, binary in (("claude", claude), ("codex", codex))]
    sequence = []
    sent = []
    route = uuid4().hex
    assert route not in env.values()
    with (home / "config.toml").open("a", encoding="utf-8") as file:
        file.write('\n[model_providers.fixture.env_http_headers]\n"X-Fixture-Route" = "CLAUDEXX_TEST_ORIGIN"\n')
    assert "CLAUDEXX_TEST_ORIGIN" not in env
    openai.routes = []

    def counts():
        assert not anthropic.captured and openai.routes == [[route]] * len(sent)
        assert len(openai.received) == len(sent)

    def verify():
        label = sequence[-1]
        verify_members(catalog / "plugins/claudexx", packages[label])
        active = [v.verify_active(label, packages)[0] for v in vendors]
        for cache in active:
            for leaf in ("bin/codexp.py", "hooks/codex.json"):
                assert (cache / leaf).lstat().st_nlink == 1
        counts()
        return active

    def change(label):
        assert label == ("beta6", "rc", "beta6", "rc")[len(sequence)]
        if sequence:
            verify()
            catalog.rename(work / ("retired-" + str(len(sequence))))
        src = root if label == "rc" else inputs / "previous"
        catalog.mkdir()
        for folder in (".claude-plugin", ".agents", "plugins/claudexx"):
            shutil.copytree(src / folder, catalog / folder)
        verify_members(catalog / "plugins/claudexx", packages[label])
        for vendor in vendors:
            vendor.activate(change_version=bool(sequence))
        sequence.append(label)
        result = verify()
        progress("Verified two active catalogs and both 32-file caches at phase " + str(len(sequence)))
        return result

    change("beta6")
    first = change("rc")
    (profile / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True, "theme": "dark"}), encoding="utf-8")
    sid, source = fixture_transcript(profile, workspace, "2.1.347")
    with listen(codex, workspace, {**env, "CLAUDEXX_TEST_ORIGIN": route}, home) as server:
        pid = transport.windows_peer.socket_peer_id(server.web_socket.socket)
        check_fixture_hook_launcher(first[1] / "hooks/codex.json", workspace, env, progress)
        with WindowsClaude([str(claude), "--resume", str(source), "--model", "haiku", "--effort", "low",
                            "--tools", ""], workspace, env) as cli:
            cli.approve_fixture_workspace()
            cli.submit("/to-codex --claude-alias claude")
            cli.wait_screen(lambda view: "Direction: Claude" in view and "codex resume" in view, "first transfer")
            binding, = (work / "bridge").rglob("binding.json")
            thread = json.loads(binding.read_bytes())["thread_id"]
            assert isolated_clipboard() == f"codex resume {thread}".encode()
        counts()
        server.request("thread/name/set", {"threadId": thread, "name": "Claudexx synthetic fixture"})
        identity = current_link(server, pid, binding, sid, thread, home)
        archive = binding.with_name("history.sqlite3")
        original = hashlib.sha256(archive.read_bytes()).digest()
        assert archive.stat().st_size
        progress("Linked Claude UUID and foreground peer verified before the first turn.")

        def linked():
            assert current_link(server, pid, binding, sid, thread, home) == identity
            assert hashlib.sha256(archive.read_bytes()).digest() == original
            counts()

        def hook(action, **event):
            active = verify()[0] / "bin/codexp.py"
            payload = json.dumps(dict(event, session_id=sid, transcript_path=str(source))).encode()
            done = subprocess.run([sys.executable, "-IB", active, action], cwd=workspace, env=env, input=payload,
                                  timeout=15, check=True, capture_output=True)
            assert len(done.stdout) <= 65536
            linked()
            return [json.loads(line) for line in done.stdout.splitlines()]

        def deliver(receipt, payload, prompt, previous):
            state = json.loads(binding.read_bytes())
            assert (state.get("return_checkpoint") or {}).get("last_receipt") == previous
            request = str(uuid4())
            offered, = hook("_plugin-return-hook", hook_event_name="UserPromptSubmit",
                            prompt_id=request, prompt=bridge.prompt(sid, receipt))
            preview = offered["hookSpecificOutput"]["additionalContext"]
            assert preview.count(prompt) == 1 and all(p not in preview for p in sent[:-1])
            response, = re.findall(r"\[codexp:return-review\] [0-9a-f-]{36} [0-9a-f]{32}", preview)
            assert response.startswith(bridge.review_marker(receipt) + " ")
            updated = json.loads(binding.read_bytes())
            attempt = updated["return_attempt"]
            assert updated.get("return_checkpoint") == state.get("return_checkpoint")
            assert attempt["receipt"] == receipt and attempt["after"] == previous
            assert attempt["prompt"] == request and attempt["checksum"] == payload["checksum"]
            hook("_plugin-return-stop", hook_event_name="Stop", prompt_id=request, last_assistant_message=response)
            confirmed = json.loads(binding.read_bytes())
            assert confirmed["return_checkpoint"]["last_receipt"] == receipt
            assert not confirmed.get("return_pending") and not confirmed.get("return_attempt")
            assert not hook("_plugin-return-hook", hook_event_name="UserPromptSubmit", prompt="Anything else?")
            assert json.loads(binding.read_bytes()) == confirmed
            verify()

        def turn(previous):
            linked()
            verify()
            prompt = "Synthetic update: Codex-cycle-" + uuid4().hex[:20]
            assert prompt not in json.dumps(openai.received)
            with WindowsTerminal([str(codex), "--remote", "unix://", "resume", thread, "--no-alt-screen"],
                                 workspace, env) as terminal:
                if not previous:
                    terminal.wait(b"1 hook is new or changed")
                    terminal.wait(b"id=startup/hooks")
                    terminal.send(b"\x1b[B\r")
                terminal.wait(b"state=idle:app=codex")
                if previous:
                    assert b"id=startup/hooks" not in terminal.output and b"hook is new or changed" not in terminal.output
                counts()
                message = codex_turn(terminal, openai, prompt, prompt.split()[-1])
                sent.append(prompt)
                linked()
                check_context(message, sid, {4}, SEED, prompt)
                assert all(json.dumps(message).count(p) == 1 for p in sent)
                offset = len(terminal.output)
                terminal.prompt("$to-claude")
                terminal.wait(b"$claudexx:to-claude", after=offset)
                terminal.send(b"\r")
                receipt = new_return(terminal, binding, previous, (openai, anthropic), (len(sent), 0))
                assert isolated_clipboard() == f"claude --resume {sid}".encode()
            linked()
            verify()
            return receipt, prompt

        first_id, prompt = turn(None)
        first_packet, first_turn = packet_check(binding.parent, sid, thread, first_id, prompt)
        progress("First RC turn, local Push, receipt and terminal close verified.")
        state = binding.read_bytes()
        change("beta6")
        assert state == binding.read_bytes()
        linked()
        deliver(first_id, first_packet, prompt, None)
        assert packet_check(binding.parent, sid, thread, first_id, prompt) == (first_packet, first_turn)
        progress("Published beta.6 read and confirmed the candidate receipt without replay.")
        state = binding.read_bytes()
        change("rc")
        assert state == binding.read_bytes()
        new_id, followup = turn(first_id)
        next_packet, _ = packet_check(binding.parent, sid, thread, new_id, followup, first_turn)
        deliver(new_id, next_packet, followup, first_id)
        assert packet_check(binding.parent, sid, thread, first_id, prompt) == (first_packet, first_turn)
        assert bridge.archived_packet(binding.parent, sid, new_id) == next_packet
        linked()
        assert len(sent) == 2 and len(sequence) == 4
        progress("Reopened same thread and rollout, fresh foreground turn, new delta only and ACK without replay.")
    counts()
    progress("Foreground process collected and both clients closed.")
    return {"candidate": PINS["rc"][0], "phases": sequence, "codex_foreground_turns": 2,
            "claude_hosted_turns": 0, "return_hooks": "synthetic", "confirmed_receipts": 2}
