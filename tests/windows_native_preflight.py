"""Opt-in official Windows agent setup and App Server preflight, without inference."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from uuid import uuid4

from codexp_cli import codexp, package_files, transport
from windows_conpty import PseudoTerminal

ROOT = Path(__file__).resolve().parents[1]


def run(command, cwd, env, timeout=30):
    return subprocess.check_output(command, cwd=cwd, env=env, encoding="utf-8", errors="replace",
                                   stderr=subprocess.STDOUT, timeout=timeout)


def assert_package(cache):
    plugin = ROOT / "plugins" / "claudexx"
    expected = {relative: package_files.read_member(plugin, relative) for relative in package_files.PLUGIN}
    installed = {path.relative_to(cache): path.read_bytes() for path in cache.rglob("*") if path.is_file()}
    if installed != expected:
        raise AssertionError("The Windows installed cache differs from the fixture marketplace.")
    digest = hashlib.sha256()
    for path, data in sorted(installed.items()):
        digest.update(path.as_posix().encode() + b"\x00" + hashlib.sha256(data).digest())
    return digest.hexdigest()


def console_probe(root, env):
    marker = "fixture-" + uuid4().hex[:12]
    script = "import sys; print('PTY READY', flush=True); print('PTY ECHO:' + sys.stdin.readline().strip(), flush=True)"
    with PseudoTerminal([sys.executable, "-I", "-u", "-c", script], root, env) as terminal:
        def wait(expected):
            deadline = time.monotonic() + 8
            output = bytearray()
            while time.monotonic() < deadline:
                output.extend(terminal.read())
                if expected in output:
                    return
                if len(output) > 65536:
                    break
            raise AssertionError("The disposable ConPTY did not reach the requested state.")

        wait(b"PTY READY")
        terminal.send(marker.encode() + b"\r")
        wait(b"PTY ECHO:" + marker.encode())


def preflight(codex_binary, claude_binary, work):
    profile = work / "claude synthetic"
    workspace = work / "workspace résumé"
    python = work / "python"
    profile.mkdir()
    workspace.mkdir()
    (profile / "settings.json").write_text(json.dumps({"syncClaudeAiPlugins": False, "syncClaudeAiSkills": False}),
                                            encoding="utf-8")
    codex_root = Path(os.environ["CODEX_HOME"])
    updater = codex_root / "app-server-daemon"
    updater.mkdir()
    (updater / "settings.json").write_text(json.dumps({"updater": {"autoUpdateEnabled": False}}), encoding="utf-8")
    with socket.socket() as guard:
        guard.bind(("127.0.0.1", 0))
        port = guard.getsockname()[1]
        (codex_root / "config.toml").write_text(f'''model = "fixture"
model_provider = "fixture"
cli_auth_credentials_store = "file"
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
''', encoding="utf-8")
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(profile), "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
               "DISABLE_AUTOUPDATER": "1", "CODEXP_HOME": str(work / "bridge"), "CODEXP_WORKSPACE": str(workspace),
               "GIT_ALLOW_PROTOCOL": "file", "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}"}
        run([sys.executable, "-I", "-m", "venv", "--without-pip", str(python)], workspace, env)
        scripts = python / "Scripts"
        shutil.copyfile(scripts / "python.exe", scripts / "python3.exe")
        env["PATH"] = os.pathsep.join(map(str, (scripts, codex_binary.parent, claude_binary.parent, env["PATH"])))
        console_probe(workspace, env)
        codex_version = run([codex_binary, "--version"], workspace, env).strip()
        claude_version = run([claude_binary, "--version"], workspace, env).strip()
        assert codex_version.endswith("0.177.4") and claude_version.startswith("2.1.347"), "Unexpected CLI version."
        for binary, action, name in ((claude_binary, "install", "claudexx@claudexx-marketplace"),
                                     (codex_binary, "add", "claudexx@claudexx-local")):
            run([binary, "plugin", "marketplace", "add", str(ROOT)], workspace, env)
            run([binary, "plugin", action, name], workspace, env)
        version = (ROOT / "plugins" / "claudexx" / "codexp_cli" / "VERSION").read_text(encoding="utf-8").strip()
        claude_cache = profile / "plugins" / "cache" / "claudexx-marketplace" / "claudexx" / version
        codex_cache = codex_root / "plugins" / "cache" / "claudexx-local" / "claudexx" / version
        assert assert_package(claude_cache) == assert_package(codex_cache)
        daemon = [codex_binary, "app-server", "daemon"]
        deadline = time.monotonic() + 20
        run(daemon + ["start"], workspace, env)
        try:
            while transport.daemon_socket(codex_root) is None:
                if time.monotonic() > deadline:
                    raise TimeoutError("Native Windows Codex did not open a protected control socket.")
                time.sleep(0.1)
            with codexp.AppServer(codex_binary, workspace, env, use_daemon=True) as server:
                assert server.web_socket, "App Server did not use the protected Windows transport."
                assert isinstance(server.request("thread/loaded/list", {}).get("data"), list)
        finally:
            run(daemon + ["stop"], workspace, env)
        return {"codex": codex_version, "claude": claude_version, "plugin_packages": version,
                "package_digest": assert_package(claude_cache), "conpty": True, "native_daemon": True,
                "submitted_model_prompts": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("codex", type=Path)
    parser.add_argument("claude", type=Path)
    args = parser.parse_args()
    work = args.report.parent
    with args.report.open("w", encoding="utf-8", buffering=1) as report:
        result = preflight(args.codex.resolve(strict=True), args.claude.resolve(strict=True), work)
        report.write(json.dumps(result) + "\n")


if __name__ == "__main__":
    main()
