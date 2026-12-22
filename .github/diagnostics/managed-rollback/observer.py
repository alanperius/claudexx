"""Observe one private Codex daemon and read-only package inventories."""
from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile

from codexp_cli import bridge, codexp, transport
from native_codex import FixtureProvider, complete_turn, native_environment

root = Path("/fixture")
LIMIT = 1024 * 1024
expected_versions = {'0.3.0-beta.4': ('beta4.zip', 28), '0.3.0-beta.6': ('phase4.zip', 32)}


def attest(cache, version):
    filename, count = expected_versions[version]
    assert cache.resolve(strict=True) == cache
    with zipfile.ZipFile(root / filename) as package:
        files = {item.filename: item for item in package.infolist()}
        assert len(files) == len(package.infolist()) == count
        expected_parents = {parent for name in files for parent in Path(name).parents}
        actual = set()
        for path in cache.rglob('*'):
            assert path.resolve(strict=True) == path
            relative = path.relative_to(cache)
            if path.is_dir():
                assert relative in expected_parents
            else:
                assert path.is_file()
                actual.add(relative.as_posix())
        assert actual == set(files)
        for name, info in files.items():
            path = cache / name
            assert path.read_bytes() == package.read(info)
            mode = stat.S_IMODE(path.stat().st_mode)
            expected = stat.S_IMODE(info.external_attr >> 16)
            assert mode & 0o700 == expected & 0o700 and not mode & ~expected


def read_file(path, root):
    require(path.is_relative_to(root) and path.resolve(strict=True) == path, 'fixture-file-scope')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and info.st_nlink == 1,
                'fixture-file-owner')
        require(info.st_size <= LIMIT, 'fixture-file-size')
        data = stream.read(LIMIT + 1)
    require(len(data) == info.st_size, 'fixture-file-changed-during-read')
    return (info.st_dev, info.st_ino), data


def bindings(binding, scratch):
    receipts = [*binding.parent.glob('*.return.json'), *binding.parent.glob('*.return-delta.json')]
    require(1 <= len(receipts) <= 12, 'fixture-expected-receipts')
    return {path.name: read_file(path, scratch) for path in [binding, *receipts]}


HEADER = "X-Claudexx-Fixture-Origin"
VARIABLE = "CLAUDEXX_TEST_ORIGIN"


class MarkedProvider(FixtureProvider):
    def do_POST(self):
        values = self.headers.get_all(HEADER, [])
        self.server.route_markers.append(values[0] if len(values) == 1 else None)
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
    identity = None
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
        identity = endpoint_identity(home)
        assert endpoint == identity[0]
        yield identity
        assert endpoint_identity(home) == identity
    except BaseException:
        primary = True
        raise
    finally:
        try:
            if transport.daemon_socket(home) is not None:
                if identity is not None:
                    assert endpoint_identity(home) == identity
                stopped = command(binary, "stop", workspace, env)
                require(stopped["status"] == "stopped", "Fixture daemon stop was not confirmed.")
                require(transport.daemon_socket(home) is None, "Fixture daemon still accessible after stop.")
            elif not primary:
                raise RuntimeError("Managed endpoint disappeared.")
        except Exception as error:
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


def endpoint_identity(home):
    path = transport.daemon_socket(home)
    assert path is not None
    info = path.lstat()
    return path, info.st_dev, info.st_ino


def check_peer(channel):
    assert transport.peer_uid(channel) == os.geteuid()
    if sys.platform == 'darwin':
        pid, = struct.unpack('i', channel.getsockopt(0, 0x002, 4))  # LOCAL_PEERPID
    else:
        pid, uid, _ = struct.unpack('iII', channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        assert uid == os.geteuid()
    assert pid > 1 and pid != os.getpid()
    return pid


def check_thread(binary, cwd, env, endpoint, thread):
    home = Path(env['CODEX_HOME'])
    assert endpoint_identity(home) == endpoint
    with codexp.AppServer(binary, cwd, env, use_daemon=True) as server:
        assert server.web_socket is not None and server.process is None
        peer = check_peer(server.web_socket.socket)
        reported = bridge.read_native_thread(server, thread, codex_home=home)
        path = Path(reported['path'])
        identity, _ = read_file(path, home)
    assert endpoint_identity(home) == endpoint
    return peer, path, identity


def verify_origins(provider, daemon, client):
    assert daemon and client and daemon != client
    assert len(provider.received) == len(provider.route_markers) == 4
    assert all(value == daemon for value in provider.route_markers)


def history_snapshot(binding, source, thread, first, last):
    assert first != last
    result = []
    for receipt in (first, last):
        value = bridge.archived_packet(binding.parent, source, receipt)
        assert value["thread"] == thread and value == bridge.packet(binding.parent, source, receipt)
        result.append(value["checksum"])
    return result


def verify_resumed_request(provider, daemon, prompt, context):
    assert len(provider.received) == len(provider.route_markers) == 5
    assert daemon and all(value == daemon for value in provider.route_markers)
    last = json.dumps(provider.received[-1])
    assert last.count(prompt) == 1 and prompt not in json.dumps(provider.received[:-1])
    assert all(last.count(item) == 1 for item in context)


def verify_delta(value, source, thread, receipt, prompt, old_turns):
    assert (value["source"], value["thread"], value["receipt"]) == (source, thread, receipt)
    record, = value["records"]
    assert record["kind"] == "userMessage" and record["text"] == prompt
    assert record["turn"] and record["turn"] not in old_turns
