"""Observe one private Codex origin and read-only package inventories."""
import json
import os
from pathlib import Path
import socket
import stat
import struct
import sys
import zipfile

from codexp_cli import bridge, codexp, transport
from mac_server import LAB, MarkedProvider, VARIABLE

root = LAB
LIMIT = 1024 * 1024
expected_versions = {'0.3.0-beta.5': ('baseline.zip', 28), '0.3.0-beta.6': ('package.zip', 32)}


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
        assert actual == set(files) or (actual == set(files) | {".orphaned_at"} and "cache" in cache.parts)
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


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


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
    assert pid > 1 and pid != os.getpid() and pid == live_peer()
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


def verify_origins(provider, origin, client):
    assert origin and client and origin != client
    assert len(provider.received) == len(provider.route_markers) == 4
    assert all(value == origin for value in provider.route_markers)


def history_snapshot(binding, source, thread, first, last):
    assert first != last
    result = []
    for receipt in (first, last):
        value = bridge.archived_packet(binding.parent, source, receipt)
        assert value["thread"] == thread and value == bridge.packet(binding.parent, source, receipt)
        result.append(value["checksum"])
    return result


def verify_resumed_request(provider, origin, prompt, context):
    assert len(provider.received) == len(provider.route_markers) == 5
    assert origin and all(value == origin for value in provider.route_markers)
    last = json.dumps(provider.received[-1])
    assert last.count(prompt) == 1 and prompt not in json.dumps(provider.received[:-1])
    assert all(last.count(item) == 1 for item in context)


def verify_delta(value, source, thread, receipt, prompt, old_turns):
    assert (value["source"], value["thread"], value["receipt"]) == (source, thread, receipt)
    record, = value["records"]
    assert record["kind"] == "userMessage" and record["text"] == prompt
    assert record["turn"] and record["turn"] not in old_turns
