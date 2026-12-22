"""Prove ordinary native resume uses a managed daemon with isolated providers."""

from contextlib import ExitStack, contextmanager
from functools import partial
import errno
import json
import os
from pathlib import Path
import hashlib
import stat
import zipfile
import socket
import subprocess
import sys
import tempfile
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


def verify_network():
    require([name for _, name in socket.if_nameindex()] == ["lo"], "Expected loopback only.")
    with socket.socket() as connection:
        connection.settimeout(1)
        try:
            connection.connect(("192.0.2.1", 9))
        except OSError as error:
            require(error.errno in {errno.ENETUNREACH, errno.EHOSTUNREACH}, "Unexpected route probe result.")
        else:
            raise RuntimeError("The fixture could reach an external address.")
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        with socket.create_connection(server.getsockname(), timeout=1) as client:
            with server.accept()[0] as peer:
                client.sendall(b"fixture")
                require(peer.recv(7) == b"fixture", "The fixture cannot use loopback.")
    print('{"network_preflight":"loopback-only"}', flush=True)


VERSION = "0.3.0-beta.5"
CLAUDE = "/native-claude/claude"
CODEX = "/native-codex/bin/codex"
CATALOG = Path("/repo")
ARCHIVE = Path("/fixture/candidate.zip")
PIN = "62e03f28fa765d1951bc5e6bc50ccc54e23d6f71751fe94f33b1751bc0324acf"


def human_rows(data, vendor):
    """Match the active entry in the uncolored, non-interactive human listing."""
    if len(data) > 65536 or b"\x1b" in data:
        return False
    lines = [line.strip(" ") for line in data.decode("utf-8").split("\n") if line.strip(" ")]
    if any(not line.isprintable() for line in lines):
        return False
    if vendor == "claude":
        names = {"claudexx@claudexx-marketplace", "❯ claudexx@claudexx-marketplace"}
        candidates = [i for i, line in enumerate(lines) if line in names]
        if len(candidates) != 1 or lines.count("Version: " + VERSION) != 1:
            return False
        return (lines[:candidates[0]] == ["Installed plugins:"]
                and lines[candidates[0]+1:] == ["Version: " + VERSION, "Scope: user", "Status: ✔ enabled"])
    if vendor == "codex":
        return (len(lines) == 4 and lines[0] == "Marketplace `claudexx-local`"
                and lines[1] in ("/repo", "/repo/.agents/plugins/marketplace.json")
                and lines[2].split() == ["PLUGIN", "STATUS", "VERSION", "SOURCE"]
                and lines[3].split() == ["claudexx@claudexx-local", "installed,", "enabled", VERSION,
                                         "/repo/plugins/claudexx"])
    raise ValueError("Unexpected CLI.")


def claude_version(data):
    """Check only the version of the first selected plugin, independent of later fields."""
    if len(data) > 65536:
        return False
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    name = "claudexx@claudexx-marketplace"
    if text.count(name) != 1:
        return False
    lines = text.split("\n")
    for line in lines:
        if not line.isprintable() or len(line) - len(line.lstrip(" ")) > 16:
            return False
    rows = [line.lstrip(" ") for line in lines]
    filled = (i for i, row in enumerate(rows) if row)
    title, item = next(filled, None), next(filled, None)
    if (item is None or rows[title] != "Installed plugins:" or rows[item] != "❯ " + name
            or item + 1 >= len(rows) or rows[item + 1] != "Version: " + VERSION):
        return False
    return sum(row.startswith("Version:") for row in rows) == 1


def row_kinds(data):
    """Keep unknown lines private. Categories never determine success."""
    fixed = {
        "Installed plugins:": "title", "Installed plugins": "title-bare",
        "claudexx@claudexx-marketplace": "id", "❯ claudexx@claudexx-marketplace": "selected",
        "Version: " + VERSION: "version", "Scope: user": "user", "Status: ✔ enabled": "enabled",
        "Status: enabled": "plain", "Status: ✓ enabled": "check",
        "Marketplace `claudexx-local`": "marketplace",
        "/repo/.agents/plugins/marketplace.json": "manifest", "/repo": "root",
        "PLUGIN STATUS VERSION SOURCE": "columns",
        "claudexx@claudexx-local installed, enabled " + VERSION + " /repo/plugins/claudexx": "local-row",
        "claudexx@claudexx-local installed, enabled " + VERSION + " ./plugins/claudexx": "relative-row",
    }
    return [fixed.get(" ".join(line.split()), "other")
            for line in data.decode("utf-8", "replace").splitlines()[:16] if line.strip()]


def separate_status(env):
    def query(args):
        response = subprocess.run(args, env=env, cwd=CATALOG, check=True, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=20)
        require(len(response.stdout) <= 65536, "Status limit.")
        return json.loads(response.stdout)

    profile = Path(env["CLAUDE_CONFIG_DIR"])
    name = "claudexx@claudexx-marketplace"
    item, = [v for v in query([CLAUDE, "plugin", "list", "--json"]) if v.get("id", v.get("name")) == name]
    meta = json.loads((profile / "plugins/known_marketplaces.json").read_bytes())["claudexx-marketplace"]
    settings = json.loads((profile / "settings.json").read_bytes())
    require(item["version"] == VERSION and (item.get("enabled") is True or settings["enabledPlugins"][name] is True)
            and Path(meta["source"].get("path", meta.get("installLocation"))).samefile(CATALOG)
            and Path(item["installPath"]).samefile(profile / "plugins/cache/claudexx-marketplace/claudexx" / VERSION),
            "Claude installation.")
    rows = query([CODEX, "plugin", "list", "--json", "--marketplace", "claudexx-local"])["installed"]
    item, = [v for v in rows if v["pluginId"] == "claudexx@claudexx-local"]
    source = item["marketplaceSource"]
    require(item["version"] == VERSION and item["installed"] is True and item["enabled"] is True
            and source["sourceType"] == "local" and Path(source["source"]).samefile(CATALOG), "Codex installation.")
    print("Both structured listings confirm the installed version and local source.", flush=True)


def attest_installed_caches(root, env):
    require(Path(env["CLAUDE_CONFIG_DIR"]) == root / "claude-fixture"
            and Path(env["CODEX_HOME"]) == root / "codex-state", "Unexpected profiles.")
    require(hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() == PIN, "ZIP checksum.")
    with zipfile.ZipFile(ARCHIVE) as archive:
        files = set(archive.namelist())
        require(len(files) == len(archive.infolist()) == 28, "ZIP inventory.")
        folders = {d for name in files for d in Path(name).parents}
        for variable, marketplace in (("CLAUDE_CONFIG_DIR", "claudexx-marketplace"),
                                      ("CODEX_HOME", "claudexx-local")):
            cache = Path(env[variable]) / "plugins/cache" / marketplace / "claudexx" / VERSION
            require(cache.resolve(strict=True) == cache and cache.is_dir(), "Cache path.")
            found = set()
            for item in cache.rglob("*"):
                require(item.resolve(strict=True) == item, "Cache alias.")
                name = item.relative_to(cache)
                mode = item.lstat().st_mode
                if stat.S_ISDIR(mode):
                    require(name in folders, "Unexpected subdirectory.")
                    continue
                require(stat.S_ISREG(mode), "Cache member type.")
                info = archive.getinfo(name.as_posix())
                expected = stat.S_IMODE(info.external_attr >> 16)
                require(mode & 0o700 == expected & 0o700 and not stat.S_IMODE(mode) & ~expected,
                        "Cache permissions.")
                require(item.read_bytes() == archive.read(info), "Cache bytes.")
                found.add(name.as_posix())
            require(found == files, "Cache inventory.")


class Guide:
    """Observe the four existing installation calls and run them from the catalog."""
    def __init__(self):
        self.commands = [
            [CLAUDE, "plugin", "marketplace", "add", "/repo"],
            [CLAUDE, "plugin", "install", "claudexx@claudexx-marketplace"],
            [CODEX, "plugin", "marketplace", "add", "/repo"],
            [CODEX, "plugin", "add", "claudexx@claudexx-local"],
        ]
        self.env = None
        self.listed = False

    def run(self, args, *, env, cwd, **options):
        if args == [CODEX, "app-server", "daemon", "stop"]:
            return subprocess.run(args, env=env, cwd=cwd, **options)
        require(self.commands and args == self.commands.pop(0), "Unexpected installation command.")
        if self.env is None:
            self.env = env
            for key in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"):
                require(not os.path.lexists(Path(env[key]) / "plugins"), "Preexisting plugins.")
        require(self.env is env and env["GIT_ALLOW_PROTOCOL"] == "file"
                and options == {"capture_output": True, "check": True, "timeout": 20}, "Installation drift.")
        return subprocess.run(args, env=env, cwd=CATALOG, stdin=subprocess.DEVNULL, **options)

    def listings(self, env):
        require(not self.commands and self.env is env and not self.listed, "Mismatch after install.")
        require(not any(k in env for k in ("FORCE_COLOR", "CLICOLOR", "CLICOLOR_FORCE", "NO_COLOR")),
                "Unexpected color override.")
        result = []
        for vendor, args in (("claude", [CLAUDE, "plugin", "list"]),
                             ("codex", [CODEX, "plugin", "list", "--marketplace", "claudexx-local"])):
            proc = subprocess.run(args, env=env, cwd=CATALOG, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=20)
            data = proc.stdout
            require(len(data) <= 65536, "Listing exceeded diagnostic limit.")
            full_layout = proc.returncode == 0 and human_rows(data, vendor)
            matched = (proc.returncode == 0 and claude_version(data)) if vendor == "claude" else full_layout
            print(json.dumps({"listing": vendor, "matched": matched, "full_layout": full_layout,
                              "stdout_pipe": True,
                              "exit_zero": proc.returncode == 0, "escape": b"\x1b" in data,
                              "version_present": VERSION.encode() in data, "stderr_empty": not proc.stderr,
                              "shape": row_kinds(data), "line_count": len(data.splitlines())}), flush=True)
            result.append(matched)
            require(proc.returncode == 0, "Listing command failed.")
        self.listed = all(result)
        separate_status(env)


def run(claude, binary, rounds):
    require(sys.platform == "linux" and os.geteuid() == 1000, "Expected the unprivileged Linux fixture.")
    verify_network()

    embedded_origin, managed_origin = uuid4().hex, uuid4().hex
    original_start = pair.start_clis
    original_claude_init = pair.ClaudeTerminal.__init__
    original_app_server = codexp.AppServer

    def observe(claude_binary, codex_binary, root, providers, count):
        _, provider = providers
        require(pair.ROOT == CATALOG and (claude_binary, codex_binary, count) == (CLAUDE, CODEX, 10),
                "Unexpected pair.")
        guide = Guide()
        provider.route_markers = []
        prove_embedded_control(codex_binary, provider, embedded_origin)
        provider.received.clear()
        provider.route_markers.clear()

        with ExitStack() as stack:
            started = False

            def launch(terminal, executable, source, workspace, env):
                nonlocal started
                if not started:
                    attest_installed_caches(root, env)
                    print("Verified both installed caches before listing.", flush=True)
                    guide.listings(env)
                    attest_installed_caches(root, env)
                    print("Verified both installed caches before transfers.", flush=True)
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

            with (patch.object(pair, "subprocess", guide),
                  patch.object(pair.ClaudeTerminal, "__init__", launch),
                  patch.object(pair.codexp, "AppServer", partial(original_app_server, use_daemon=True))):
                original_start(claude_binary, codex_binary, root, providers, count)
            require(started, "The managed fixture never started.")
            require(len(provider.route_markers) == len(provider.received) > 0
                    and set(provider.route_markers) == {managed_origin},
                    "The standard resume path did not prove the managed request origin.")
            print("Ordinary Codex resume confirmed the managed origin for every paired request.", flush=True)

            attest_installed_caches(root, guide.env)
            print("Verified both installed caches after transfers.", flush=True)
            require(guide.listed, "Human listing not confirmed.")

    sys.argv = ["native_agent_pair", "--claude", claude, "--rounds", str(rounds)]
    require(binary == pair.shutil.which("codex"), "Unexpected native Codex launcher.")
    with patch.object(pair, "FixtureProvider", MarkedProvider), patch.object(pair, "start_clis", observe):
        pair.main()


if __name__ == "__main__":
    try:
        require(len(sys.argv) in {2, 3}, "Unexpected fixture arguments.")
        rounds = int(sys.argv[2]) if len(sys.argv) == 3 else 1
        require(rounds in {1, 10}, "Unexpected fixture round count.")
        run(sys.argv[1], pair.shutil.which("codex"), rounds)
    except (AssertionError, KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Managed resume diagnostic failed ({type(error).__name__}).", file=sys.stderr)
        raise SystemExit(1) from None
