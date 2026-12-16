"""Opt-in official Windows agent setup and App Server preflight, without inference."""

import argparse
from contextlib import contextmanager, ExitStack
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import traceback
from uuid import uuid4
from unittest.mock import patch

from codexp_cli import codexp, package_files, transport
from windows_conpty import PseudoTerminal

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "0.3.0-beta.5"
CANDIDATE = "0.3.0-beta.6"
CANDIDATE_CACHE_DIGEST = "becc6d855ca35f62bbb0b298e5e8f91a11151d363e7c3359c7a0245daed6518a"
VERSION_FILES = (Path(".claude-plugin/plugin.json"), Path(".codex-plugin/plugin.json"), Path("codexp_cli/VERSION"))


class NativeCommandError(RuntimeError):
    pass


def run(command, cwd, env, timeout=30, *, version_output=False):
    with tempfile.TemporaryFile() as output:
        result = subprocess.run(command, cwd=cwd, env=env, stdout=output, stderr=subprocess.STDOUT, timeout=timeout)
        size = output.seek(0, os.SEEK_END)
        if version_output and size > 2048:
            raise NativeCommandError(f"{Path(command[0]).name} produced oversized version output")
        output.seek(max(0, size - 2048))
        last_output = output.read(2048).decode("utf-8", errors="replace")
    if result.returncode:
        markers = {"access is denied": "access denied", "not a git repository": "invalid local catalog",
                   "failed to initialize": "initialization failure", "already running": "already running",
                   "could not find": "missing fixture file", "unrecognized subcommand": "unexpected command syntax",
                   "could not read username": "Git credentials requested", "could not resolve host": "DNS failure",
                   "remote branch": "branch resolution", "ssl certificate": "Git TLS failure",
                   "not a git command": "Git helper unavailable",
                   "not recognized": "command unavailable", "transport 'https' not allowed": "HTTPS transport refused",
                   "unable to create": "Git checkout could not create files", "filename too long": "Windows path limit",
                   "failed to connect": "Git connection failure", "rpc failed": "Git RPC failure",
                   "failed to clone": "Git clone failure"}
        explanation = next((label for phrase, label in markers.items() if phrase in last_output.lower()), "unknown")
        raise NativeCommandError(f"{Path(command[0]).name} exit {result.returncode} ({explanation})")
    return last_output


def assert_package(cache, plugin):
    expected = {relative.as_posix(): package_files.read_member(plugin, relative) for relative in package_files.PLUGIN}
    installed = {path.relative_to(cache).as_posix(): path.read_bytes() for path in cache.rglob("*") if path.is_file()}
    if installed != expected:
        changed = [path for path in expected.keys() & installed.keys() if installed[path] != expected[path]]
        line_endings = sum(installed[path].replace(b"\r\n", b"\n") == expected[path].replace(b"\r\n", b"\n")
                           for path in changed)
        raise AssertionError(f"Windows cache mismatch: missing={len(expected.keys() - installed.keys())}, "
                             f"extra={len(installed.keys() - expected.keys())}, changed={len(changed)}, "
                             f"line_endings_only={line_endings}.")
    digest = hashlib.sha256()
    for name, data in sorted(installed.items()):
        digest.update(name.encode() + b"\x00" + hashlib.sha256(data).digest())
    return digest.hexdigest()


def archived_state(work):
    binding, = (work / "bridge").rglob("binding.json")
    archive = binding.with_name("history.sqlite3")
    if not archive.stat().st_size or not json.loads(binding.read_bytes()).get("return_checkpoint"):
        raise AssertionError("The Windows lifecycle fixture requires an exercised archive and checkpoint.")
    return tuple(hashlib.sha256(path.read_bytes()).digest() for path in (binding, archive))


def verify_reinstall(claude, codex, work, workspace, env, claude_cache, codex_cache, digest):
    before = archived_state(work)
    for binary, remove, install, name, cache, remove_options in (
        (claude, "uninstall", "install", "claudexx@claudexx-marketplace", claude_cache, ("--keep-data",)),
        (codex, "remove", "add", "claudexx@claudexx-local", codex_cache, ()),
    ):
        run([binary, "plugin", remove, name, *remove_options], workspace, env)
        if archived_state(work) != before:
            raise AssertionError("The fixture binding or archive changed during plugin removal.")
        run([binary, "plugin", install, name], workspace, env)
        if (assert_package(cache, ROOT / "plugins" / "claudexx") != digest
                or archived_state(work) != before):
            raise AssertionError("The installed package, fixture binding or archive changed during reinstall.")


def copy_lifecycle_catalog(work):
    catalog = work / "versioned fixture catalog"
    catalog.mkdir()
    package = Path("plugins") / "claudexx"
    for member in (Path(".claude-plugin/marketplace.json"), Path(".agents/plugins/marketplace.json"),
                   *(package / path for path in package_files.PLUGIN)):
        target = catalog / member
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(package_files.read_member(ROOT, member))
    return catalog


def set_fixture_version(package, previous, version):
    old, new = previous.encode(), version.encode()
    for relative in VERSION_FILES:
        path = package / relative
        data = path.read_bytes()
        if data.count(old) != 1 or new in data:
            raise AssertionError("Unexpected version fields in the fixture catalog.")
        path.write_bytes(data.replace(old, new))


def verify_version_cycle(claude, codex, work, workspace, env, catalog, baseline_digest, progress):
    plugin = catalog / "plugins" / "claudexx"
    state = archived_state(work)
    for previous, version, expected in ((BASELINE, CANDIDATE, CANDIDATE_CACHE_DIGEST),
                                        (CANDIDATE, BASELINE, baseline_digest)):
        set_fixture_version(plugin, previous, version)
        if assert_package(plugin, plugin) != expected:
            raise AssertionError("The versioned fixture differs from the qualified distribution.")
        progress(f"Refreshing both local-catalog plugin caches for {version}")
        for command in (
            [claude, "plugin", "marketplace", "update", "claudexx-marketplace"],
            [claude, "plugin", "update", "claudexx@claudexx-marketplace", "--scope", "user"],
            [codex, "plugin", "remove", "claudexx@claudexx-local"],
            [codex, "plugin", "add", "claudexx@claudexx-local"],
        ):
            run(command, workspace, env)
            if archived_state(work) != state:
                raise AssertionError("A version change modified the fixture archive or binding.")
        listings = json.loads(run([claude, "plugin", "list", "--json"], workspace, env))
        entries = [item for item in listings if item.get("id") == "claudexx@claudexx-marketplace"]
        if len(entries) != 1 or entries[0].get("version") != version:
            raise AssertionError("Claude has not switched to the expected version.")
        for profile, marketplace in (("CLAUDE_CONFIG_DIR", "claudexx-marketplace"), ("CODEX_HOME", "claudexx-local")):
            cache = Path(env[profile]) / "plugins" / "cache" / marketplace / "claudexx" / version
            if assert_package(cache, plugin) != expected:
                raise AssertionError("A versioned installed package differs from the qualified distribution.")


def verify_https_marketplaces(claude, codex, work, workspace, env, version, progress):
    root = work / "public HTTPS fixture"
    locations = {key: root / name for key, name in (
        ("USERPROFILE", "home"), ("APPDATA", "roaming"), ("LOCALAPPDATA", "local"),
        ("CLAUDE_CONFIG_DIR", "claude"), ("CODEX_HOME", "codex"),
    )}
    for location in locations.values():
        location.mkdir(parents=True)
    git_directory = Path(env["SYSTEMROOT"]).parent / "Program Files" / "Git" / "cmd"
    if not (git_directory / "git.exe").is_file():
        raise AssertionError("The standard Windows fixture lacks Git for the anonymous marketplace check.")
    public = {**env, **{key: str(path) for key, path in locations.items()}, "HOME": str(locations["USERPROFILE"]),
              "PATH": os.pathsep.join((str(git_directory), env["PATH"])),
              "GIT_ALLOW_PROTOCOL": "https", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
              "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never", "GIT_CONFIG_COUNT": "2",
              "GIT_CONFIG_KEY_0": "credential.helper", "GIT_CONFIG_VALUE_0": "",
              "GIT_CONFIG_KEY_1": "core.autocrlf", "GIT_CONFIG_VALUE_1": "false",
              "OPENAI_BASE_URL": "http://127.0.0.1:1/v1", "ANTHROPIC_BASE_URL": "http://127.0.0.1:1"}
    public.pop("ANTHROPIC_API_KEY", None)
    repository = "https://github.com/alanperius/claudexx.git"
    branch = "ci-beta6-https-fixture"

    def attempt(label, command, command_env):
        progress(label)
        try:
            run(command, workspace, command_env, timeout=120)
        except NativeCommandError as exc:
            progress(f"Marketplace check failed ({exc}).")
            return False
        return True

    claude_profile = locations["CLAUDE_CONFIG_DIR"]
    claude_mode = "native-https"
    source = f"{repository}#{branch}"
    claude_public = {**public, "GIT_ALLOW_PROTOCOL": "https:file"}
    claude_installed = attempt("Claude anonymous install", [
        claude, "plugin", "install", "claudexx", "--marketplace", source], claude_public)
    if not claude_installed:
        claude_profile = root / "claude-two-step"
        claude_profile.mkdir()
        second = {**claude_public, "CLAUDE_CONFIG_DIR": str(claude_profile)}
        added = attempt("Claude anonymous marketplace", [claude, "plugin", "marketplace", "add", source], second)
        claude_installed = added and attempt("Claude candidate install", [
            claude, "plugin", "install", "claudexx@claudexx-marketplace"], second)
    codex_added = attempt("Codex anonymous marketplace", [
        codex, "plugin", "marketplace", "add", repository, "--ref", branch], public)
    codex_installed = codex_added and attempt("Codex candidate install", [
        codex, "plugin", "add", "claudexx@claudexx-local"], public)
    if not claude_installed:
        checkout = root / "direct-checkout"
        reachable = attempt("Direct Git HTTPS clone for the Claude fixture", [
            git_directory / "git.exe", "clone", "--quiet", "--depth", "1", "--single-branch", "--no-tags",
            "--branch", branch, repository, str(checkout)], public)
        progress(f"Direct anonymous HTTPS clone succeeded={reachable}")
        if reachable:
            assert_package(checkout / "plugins" / "claudexx", ROOT / "plugins" / "claudexx")
            claude_profile = root / "claude-local-catalog"
            claude_profile.mkdir()
            local = {**public, "CLAUDE_CONFIG_DIR": str(claude_profile), "GIT_ALLOW_PROTOCOL": "file"}
            registered = attempt("Claude marketplace from the verified HTTPS checkout", [
                claude, "plugin", "marketplace", "add", str(checkout)], local)
            claude_installed = registered and attempt("Claude candidate install from the local catalog", [
                claude, "plugin", "install", "claudexx@claudexx-marketplace"], local)
            claude_mode = "local-marketplace-from-https"
    for label, installed, location, marketplace in (
        ("Claude", claude_installed, claude_profile, "claudexx-marketplace"),
        ("Codex", codex_installed, locations["CODEX_HOME"], "claudexx-local"),
    ):
        if installed:
            cache = location / "plugins" / "cache" / marketplace / "claudexx" / version
            try:
                assert_package(cache, ROOT / "plugins" / "claudexx")
            except AssertionError as exc:
                progress(f"{label} fixture cache verification failed ({exc}).")
                raise
            progress(f"Verified {label} cache bytes from anonymous HTTPS.")
    if not (claude_installed and codex_installed):
        raise NativeCommandError("One or more anonymous marketplace operations failed.")
    return {"claude": claude_mode, "codex": "native-https"}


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


def preflight(codex_binary, claude_binary, work, progress, *, rounds=0, diagnose_hook=False):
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
    with ExitStack() as stack:
        if rounds:
            from native_fixture_providers import loopback_pair
            from windows_native_roundtrip import (diagnostic_marketplace, prepare_short_resume,
                                                  start_round_trips, verify_short_resume)

            anthropic, openai = stack.enter_context(loopback_pair())
            anthropic_port, openai_port = anthropic.server_port, openai.server_port
        else:
            guard = stack.enter_context(socket.socket())
            guard.bind(("127.0.0.1", 0))
            anthropic_port = openai_port = guard.getsockname()[1]
        (codex_root / "config.toml").write_text(f'''model = "fixture"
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
base_url = "http://127.0.0.1:{openai_port}/v1"
wire_api = "responses"
requires_openai_auth = false
supports_websockets = false
[projects.{json.dumps(str(workspace), ensure_ascii=False)}]
trust_level = "trusted"
''', encoding="utf-8")
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(profile), "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
               "DISABLE_AUTOUPDATER": "1", "CODEXP_HOME": str(work / "bridge"), "CODEXP_WORKSPACE": str(workspace),
               "GIT_ALLOW_PROTOCOL": "file", "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{anthropic_port}",
               "PATHEXT": ".COM;.EXE;.BAT;.CMD"}
        if rounds:
            env.update(ANTHROPIC_API_KEY="fixture-not-a-credential", CLAUDE_CODE_DISABLE_THINKING="1",
                       TERM="xterm-256color")
        progress("Preparing the disposable Python interpreter")
        run([sys.executable, "-I", "-m", "venv", "--without-pip", str(python)], workspace, env)
        scripts = python / "Scripts"
        shutil.copyfile(scripts / "python.exe", scripts / "python3.exe")
        env["PATH"] = os.pathsep.join(map(str, (scripts, codex_binary.parent, claude_binary.parent, env["PATH"])))
        progress("Checking ConPTY")
        console_probe(workspace, env)
        progress("Verifying the official CLI versions")
        codex_version, claude_version = "0.177.4", "2.1.347"
        codex_reported = run([codex_binary, "--version"], workspace, env, version_output=True).strip()
        claude_reported = run([claude_binary, "--version"], workspace, env, version_output=True).strip()
        assert codex_reported in (codex_version, f"codex-cli {codex_version}"), "Unexpected Codex CLI version."
        assert claude_reported in (claude_version, f"{claude_version} (Claude Code)"), "Unexpected Claude CLI version."
        progress("Installing both official plugins from the fixture marketplace")
        lifecycle_market = copy_lifecycle_catalog(work) if rounds and not diagnose_hook else ROOT
        codex_market = diagnostic_marketplace(ROOT, work) if diagnose_hook else lifecycle_market
        for binary, action, name, marketplace in ((claude_binary, "install", "claudexx@claudexx-marketplace", lifecycle_market),
                                                  (codex_binary, "add", "claudexx@claudexx-local", codex_market)):
            run([binary, "plugin", "marketplace", "add", str(marketplace)], workspace, env)
            run([binary, "plugin", action, name], workspace, env)
        version = (ROOT / "plugins" / "claudexx" / "codexp_cli" / "VERSION").read_text(encoding="utf-8").strip()
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-z]+\.[0-9]+)?", version):
            raise AssertionError("Unexpected plugin version.")
        claude_cache = profile / "plugins" / "cache" / "claudexx-marketplace" / "claudexx" / version
        codex_cache = codex_root / "plugins" / "cache" / "claudexx-local" / "claudexx" / version
        progress("Checking both installed plugin packages")
        digest = assert_package(claude_cache, ROOT / "plugins" / "claudexx")
        codex_digest = assert_package(codex_cache, codex_market / "plugins" / "claudexx")
        if not diagnose_hook:
            assert digest == codex_digest
        progress("Checking the official foreground App Server on its protected control socket")
        short_resume = None
        with foreground_app_server(codex_binary, workspace, env, codex_root) as server:
            if rounds:
                start_round_trips(claude_binary, codex_binary, work, workspace, env, server, claude_cache, codex_cache,
                                  anthropic, openai, rounds, progress, diagnose_hook=diagnose_hook)
                if not diagnose_hook:
                    temporary = stack.enter_context(tempfile.TemporaryDirectory(prefix="resume-", dir=work))
                    short_resume = prepare_short_resume(Path(temporary).resolve(), workspace, env, openai, claude_cache)
        if short_resume is not None:
            progress("Starting a fresh foreground App Server with the linked fixture stored on disk")
            with foreground_app_server(codex_binary, workspace, env, codex_root) as server:
                verify_short_resume(codex_binary, workspace, env, server, openai, short_resume, progress)
        marketplaces = None
        reinstalled = False
        version_cycle = False
        if rounds and not diagnose_hook:
            progress("Verifying Windows reinstall after closing the fixture sessions")
            before = len(openai.received), len(anthropic.captured)
            verify_reinstall(claude_binary, codex_binary, work, workspace, env, claude_cache, codex_cache, digest)
            assert before == (len(openai.received), len(anthropic.captured))
            reinstalled = True
            verify_version_cycle(claude_binary, codex_binary, work, workspace, env, lifecycle_market, digest, progress)
            assert before == (len(openai.received), len(anthropic.captured))
            version_cycle = True
            progress("Checking official Windows marketplace clients over anonymous HTTPS")
            marketplaces = verify_https_marketplaces(claude_binary, codex_binary, work, workspace, env, version, progress)
        return {"codex": codex_version, "claude": claude_version, "plugin_packages": version,
                "claude_package_digest": digest, "codex_package_digest": codex_digest,
                "instrumented_codex_hook": diagnose_hook, "conpty": True, "foreground_app_server": True,
                "verified_round_trips": rounds, "verified_closed_resume_and_retry": bool(rounds),
                "verified_short_resume": short_resume is not None,
                "verified_reinstall": reinstalled, "verified_version_cycle": version_cycle,
                "verified_anonymous_marketplaces": marketplaces,
                "codex_loopback_requests": len(openai.received) if rounds else 0,
                "claude_loopback_requests": len(anthropic.captured) if rounds else 0}


def stop_foreground(process):
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


@contextmanager
def foreground_app_server(binary, workspace, env, home):
    # The hosted account runs in a Job Object without breakaway. A foreground
    # server tests native transport without attempting to detach a managed daemon.
    process = subprocess.Popen([binary, "app-server", "--listen", "unix://"], cwd=workspace, env=env,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        resolve = transport.daemon_socket
        deadline = time.monotonic() + 18
        endpoint = resolve(home)
        while endpoint is None:
            if process.poll() is not None:
                raise NativeCommandError(f"Foreground App Server exited with code {process.returncode}")
            if time.monotonic() > deadline:
                raise TimeoutError("Native Windows Codex did not open a protected control socket.")
            time.sleep(0.1)
            endpoint = resolve(home)

        def require_endpoint(target):
            if target != home or resolve(target) != endpoint:
                raise PermissionError("The foreground Windows App Server is no longer available.")
            return endpoint

        with (patch.object(transport, "daemon_socket", side_effect=require_endpoint),
              codexp.AppServer(binary, workspace, env, use_daemon=True) as server):
            assert server.web_socket, "App Server did not use the protected Windows transport."
            assert transport.windows_peer.socket_peer_id(server.web_socket.socket) == process.pid, "Unexpected foreground App Server PID."
            assert isinstance(server.request("thread/loaded/list", {}).get("data"), list)
            yield server
    except BaseException as exc:
        try:
            stop_foreground(process)
        except (OSError, subprocess.SubprocessError) as cleanup:
            exc.add_note(type(cleanup).__name__)
        raise
    else:
        stop_foreground(process)


def disposable_codex_home(report):
    root = Path(os.environ["CLAUDEXX_HOSTED_FIXTURE_ROOT"])
    home = root / "codex"
    if report != root / "result.txt" or Path(os.environ["CODEX_HOME"]) != home:
        raise ValueError("The Windows test requires its launcher-assigned fixture paths.")
    for directory in (root, home):
        info = directory.lstat()
        if (directory.resolve(strict=True) != directory or not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("The Windows test requires physical fixture directories.")
    if any(home.iterdir()):
        raise ValueError("The Windows test requires a new empty CODEX_HOME.")
    return home


def report_error(report, exc):
    frame = traceback.extract_tb(exc.__traceback__)[-1]
    print(f"{type(exc).__name__} at {Path(frame.filename).name}:{frame.lineno}", file=report)
    if isinstance(exc, NativeCommandError):
        print(str(exc), file=report)
    elif isinstance(exc, OSError):
        print(f"OS code {getattr(exc, 'winerror', None) or exc.errno}", file=report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("codex", type=Path)
    parser.add_argument("claude", type=Path)
    parser.add_argument("--rounds", type=int, choices=range(11), default=0)
    parser.add_argument("--diagnose-hook", action="store_true")
    args = parser.parse_args()
    if args.diagnose_hook and not args.rounds:
        parser.error("Hook diagnostics require the isolated round-trip fixture.")
    home = disposable_codex_home(args.report)
    with args.report.open("x", encoding="utf-8", buffering=1) as report:
        try:
            result = preflight(args.codex.resolve(strict=True), args.claude.resolve(strict=True), home.parent,
                               lambda stage: print(stage, file=report, flush=True), rounds=args.rounds,
                               diagnose_hook=args.diagnose_hook)
            if args.rounds:
                shutil.rmtree(home.parent / "bridge")
            # Only the disposable account can enter the server's private control
            # directory. Leave it to runner teardown if preflight did not finish.
            shutil.rmtree(home)
            report.write(json.dumps(result) + "\n")
        except Exception as exc:
            report_error(report, exc)
            print("Fixture directory cleanup deferred to hosted runner teardown.", file=report)
            raise SystemExit(1) from None


if __name__ == "__main__":
    main()
