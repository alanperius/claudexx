"""Private concurrent SQLite import fixture. No agents or real profiles."""

import contextlib
import errno
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import socket
import stat
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
import uuid
import zipfile


ROOT = Path(__file__).absolute().parent
SCRATCH = ROOT / "temp"
PRODUCT = ROOT / "product"
ZIP_SHA = "18fe885ddfec28c526f084ab3a4bbbac7cdfd0f1c88b6e983dd0410bb0a95a59"


def require(condition, label):
    if not condition:
        raise ValueError(label)


def fingerprint(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def physical_directory(path):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400
            and path.resolve(strict=True) == path, "fixture-directory")
    return path


def require_host():
    physical_directory(ROOT)
    physical_directory(SCRATCH)
    parent = physical_directory(Path(os.environ["FIXTURE_RUNNER_TEMP"]))
    require(ROOT.parent == parent and re.fullmatch(r"cx-growth[.][a-zA-Z0-9]{8}", ROOT.name),
            "fixture-root")
    require(Path(os.environ["HOME"]).absolute() == ROOT / "home"
            and Path(os.environ["TMPDIR"]).absolute() == SCRATCH, "fixture-environment")
    require(sys.platform == "linux" and sys.version_info[:3] == (3, 12, 13)
            and platform.machine() == "x86_64", "linux-x64")
    require(os.getuid() == os.geteuid() and os.geteuid() > 0
            and os.getgid() == os.getegid() and not os.getgroups(), "runner-identity")
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
    require(status["NoNewPrivs"].strip() == "1"
            and all(int(status[key].strip(), 16) == 0 for key in ("CapEff", "CapPrm", "CapBnd")),
            "runner-capabilities")
    descriptors = set()
    for item in os.listdir("/proc/self/fd"):
        try:
            os.fstat(int(item))
        except OSError as error:
            if error.errno != errno.EBADF:
                raise
        else:
            descriptors.add(int(item))
    require(descriptors == {0, 1, 2}, "runner-descriptors")
    namespace = os.readlink("/proc/self/ns/net")
    parent_namespace = os.environ["FIXTURE_PARENT_NETNS"]
    require(re.fullmatch(r"net:\[[0-9]+\]", namespace)
            and re.fullmatch(r"net:\[[0-9]+\]", parent_namespace)
            and namespace != parent_namespace, "runner-network-namespace")
    require({name for _, name in socket.if_nameindex()} == {"lo"}, "runner-socket-interfaces")
    device_rows = Path("/proc/self/net/dev").read_text().splitlines()[2:]
    require([row.partition(":")[0].strip() for row in device_rows if row.strip()] == ["lo"],
            "runner-proc-interfaces")
    for version in (4, 6):
        result = subprocess.run(["/usr/sbin/ip", "-j", f"-{version}", "route", "show", "table", "all"],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=2, check=False)
        require(result.returncode == 0 and not result.stderr and len(result.stdout) < 4096,
                f"runner-ipv{version}-route-query")
        require(json.loads(result.stdout) == [], f"runner-ipv{version}-route-list")
    # /proc may omit the header when the main IPv4 table is not listed. Only the
    # validated Netlink dumps above establish that there are no routes.
    proc_routes = [row.split() for row in Path("/proc/self/net/route").read_text().splitlines() if row.strip()]
    header = "Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT".split()
    require(not proc_routes or proc_routes == [header], "runner-ipv4-proc-format")
    with socket.socket() as connection:
        connection.settimeout(1)
        try:
            connection.connect(("192.0.2.1", 9))
        except OSError as error:
            require(error.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH), "external-route-expectation")
        else:
            raise ValueError("unexpected-external-route")
    return "header" if proc_routes else "header-absent"


def load_product(*, install):
    archive = ROOT / "package.zip"
    meta = archive.lstat()
    require(stat.S_ISREG(meta.st_mode) and not getattr(meta, "st_file_attributes", 0) & 0x400
            and fingerprint(archive) == ZIP_SHA, "package-pin")
    if install:
        PRODUCT.mkdir(mode=0o700)
    physical_directory(PRODUCT)
    with zipfile.ZipFile(archive) as package:
        members = package.infolist()
        require(len(members) == len({file.filename for file in members}) == 32
                and package.testzip() is None, "package-inventory")
        for file in members:
            relative = PurePosixPath(file.filename)
            require(not file.is_dir() and not relative.is_absolute() and ".." not in relative.parts
                    and ":" not in file.filename and chr(92) not in file.filename
                    and stat.S_ISREG(file.external_attr >> 16), "package-member")
            path = PRODUCT / file.filename
            expected = package.read(file)
            if install:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as destination:
                    destination.write(expected)
            require(path.resolve(strict=True) == path and path.is_file()
                    and path.read_bytes() == expected, "package-bytes")
    sys.path.insert(0, str(PRODUCT))
    from codexp_cli import bridge, codexp, history

    for module in (bridge, codexp, history):
        require(Path(module.__file__).resolve(strict=True) == PRODUCT / "codexp_cli" / (module.__name__.rsplit(".", 1)[-1] + ".py"),
                "module-origin")
    return bridge, codexp, history


def mark(control, name, payload):
    target = control / name
    pending = control / (name + ".pending")
    require(not os.path.lexists(target), "marker-reuse")
    with pending.open("x", encoding="ascii") as output:
        json.dump(payload, output)
    pending.replace(target)


def wait_mark(control, name, processes=(), *, timeout=10):
    deadline = time.monotonic() + timeout
    path = control / name
    while time.monotonic() < deadline:
        if path.is_file():
            require(not path.is_symlink() and path.stat().st_size < 4096, "marker-path")
            return json.loads(path.read_bytes())
        require(all(process.poll() is None for process in processes), "child-ended-before-marker")
        time.sleep(0.02)
    raise ValueError("fixture-marker-timeout")


def stop_own(process):
    if process.poll() is None:
        process.kill()
        process.wait(timeout=4)


def finish(handle, expected, *, timeout=15):
    status = handle.process.wait(timeout=timeout)
    handle.stdout.seek(0)
    handle.stderr.seek(0)
    blob = handle.stdout.read(4097)
    if status != 0:
        try:
            label = json.loads(blob).get("failure", "")
        except (ValueError, AttributeError):
            label = ""
        if acceptable_label(label):
            raise ValueError("child-" + label)
    require(status == 0 and not handle.stderr.read(1) and len(blob) <= 4096 and json.loads(blob) == expected,
            "worker-result")


def acceptable_label(label):
    return isinstance(label, str) and label.isascii() and label.replace("-", "").isalnum() and len(label) <= 80

SESSION = str(uuid.UUID(int=901))
LIMIT = 645
PARTIAL = "última linha ainda não confirmada"
SOURCE_NAME = SESSION + ".jsonl"


def message_id(number):
    return str(uuid.UUID(int=1000 + number))


def text(number):
    return f"Café fictício número {number}."


def line(number):
    role = "user" if number % 2 else "assistant"
    record = {
        "type": role,
        "uuid": message_id(number),
        "parentUuid": message_id(number - 1) if number > 1 else None,
        "sessionId": SESSION,
        "message": {"role": role, "content": text(number)},
    }
    return json.dumps(record, ensure_ascii=False).encode("utf-8") + b"\n"


def file_change(path, data):
    with path.open("ab") as stream:
        require(stream.write(data) == len(data), "fixture-source-write")
        stream.flush()
        os.fsync(stream.fileno())


def checkpoints():
    offsets = [0]
    for number in range(1, LIMIT + 1):
        offsets.append(offsets[-1] + len(line(number)))
    return offsets


def source_for(batch):
    return physical_directory(batch / "profile" / "projects" / "fictional") / SOURCE_NAME


def create_source(path, history):
    if history.win:
        history.win.new_private_file(path)
    else:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        os.close(os.open(path, flags, 0o600))
    require(path.stat().st_size == 0, "source-not-empty")


def writer(batch, control, phase, history):
    source = source_for(batch)
    offsets = checkpoints()
    partial = line(130).index("é".encode("utf-8")) + 1
    old_size, new_size = {
        "grow": (offsets[129] + partial, offsets[131]),
        "shrink": (offsets[645], offsets[644]),
    }[phase]
    identity = list(history.source_identity(source))
    require(identity == wait_mark(control, phase + "-ready")["identity"]
            and source.stat().st_size == old_size, "writer-snapshot")
    if phase == "grow":
        file_change(source, line(130)[partial:] + line(131))
    else:
        with source.open("r+b", buffering=0) as stream:
            require(os.fstat(stream.fileno()).st_size == old_size, "truncate-size")
            stream.truncate(new_size)
            os.fsync(stream.fileno())
    require(list(history.source_identity(source)) == identity
            and source.stat().st_size == new_size, "writer-identity-size")
    mark(control, phase + "-done", {"identity": identity, "size": new_size})
    return {"phase": phase, "writer": "complete"}


def spawn(stack, batch, control, phase):
    out = stack.enter_context(tempfile.TemporaryFile(dir=control))
    err = stack.enter_context(tempfile.TemporaryFile(dir=control))
    args = [sys.executable, "-IB", __file__, "--writer", str(batch), phase]
    process = subprocess.Popen(args, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
    stack.callback(stop_own, process)
    return SimpleNamespace(process=process, stdout=out, stderr=err)


def inspect_archive(history, storage, archive, expected_count, expected_bytes, offsets, *, partial=False):
    with storage.archive_reader(archive.parent), history.read_archive(archive) as database:
        require([row[0] for row in database.execute("PRAGMA quick_check")] == ["ok"], "sqlite-quick-check")
        report = history.metadata(database)
        rows = list(database.execute("SELECT * FROM records ORDER BY seq"))
        links = [tuple(row) for row in database.execute("SELECT * FROM links ORDER BY id")]
        require(len(rows) == len(links) == expected_count, "archive-row-count")
        for number, row in enumerate(rows, 1):
            require(row[0] == number and row[1] == message_id(number)
                    and row[2] == (message_id(number - 1) if number > 1 else None)
                    and row[-1] == offsets[number] and history.row_text(row) == text(number),
                    "archive-row-order-content")
    source_hash = hashlib.sha256(b"".join(line(number) for number in range(1, expected_count + 1)))
    require(report["checkpoint"] == offsets[expected_count] and report["source_bytes"] == expected_bytes
            and report["sha256"] == source_hash.hexdigest() and report["uuid"] == SESSION
            and report["leaf"] == message_id(expected_count)
            and report["records"] == report["identified"] == report["preserved"] == expected_count
            and report["omissions"] == ({PARTIAL: 1} if partial else {}), "archive-report")
    return report, [tuple(row) for row in rows], links


def synchronized_ingest(history, profile, source, archive, batch, control, phase, prior, expected_size, result_size):
    original = history.parse_source
    source_id = list(history.source_identity(source))
    called = False
    changes = 0

    with contextlib.ExitStack() as stack:
        child = spawn(stack, batch, control, phase)

        def parse(file, snapshot_bytes, db, sid, **kwargs):
            nonlocal called, changes
            require(not called and db.in_transaction and sid == SESSION and kwargs["prior"] == prior
                    and snapshot_bytes == expected_size == os.fstat(file.fileno()).st_size, "ingest-boundary")
            called = True
            mark(control, phase + "-ready", {"identity": source_id})
            try:
                finished = wait_mark(control, phase + "-done", timeout=12)
            except ValueError:
                if child.process.poll() is not None:
                    finish(child, {"phase": phase, "writer": "complete"})
                raise
            require(finished == {"identity": source_id, "size": result_size}
                    and os.fstat(file.fileno()).st_size == result_size
                    and list(history.source_identity(source)) == source_id, "ingest-concurrent-change")
            before = db.total_changes
            try:
                return original(file, snapshot_bytes, db, sid, **kwargs)
            finally:
                changes = db.total_changes - before

        try:
            with history.locked(archive.parent), patch.object(history, "parse_source", parse):
                result = history.ingest(source, archive, SESSION, profile)
        except history.TransferError as exc:
            require(phase == "shrink" and str(exc) == "The transcript shrank during processing."
                    and changes >= 512, "expected-shrink-after-sqlite-writes")
            result = None
        finish(child, {"phase": phase, "writer": "complete"})
        require(called and (result is None) == (phase == "shrink"), "unexpected-ingest-status")
    return result, changes


def coordinator(batch):
    _, _, history = load_product(install=True)
    from codexp_cli import storage

    require(Path(storage.__file__).resolve(strict=True) == PRODUCT / "codexp_cli" / "storage.py",
            "storage-module-origin")
    profile = history.private_dir(batch / "profile")
    source = history.private_dir(history.private_dir(profile / "projects") / "fictional") / SOURCE_NAME
    archive = history.private_dir(batch / "archive") / "history.sqlite3"
    control = history.private_dir(batch / "control")
    offsets = checkpoints()
    create_source(source, history)
    file_change(source, b"".join(line(number) for number in range(1, 129)))
    with history.locked(archive.parent):
        initial = history.ingest(source, archive, SESSION, profile)
    require(inspect_archive(history, storage, archive, 128, offsets[128], offsets)[0] == initial,
            "initial-report")

    partial = line(130).index("é".encode("utf-8")) + 1
    snapshot_size = offsets[129] + partial
    file_change(source, line(129) + line(130)[:partial])
    grown, _ = synchronized_ingest(history, profile, source, archive, batch, control, "grow",
                                   initial, snapshot_size, offsets[131])
    require(inspect_archive(history, storage, archive, 129, snapshot_size, offsets, partial=True)[0] == grown,
            "growth-snapshot")
    with history.locked(archive.parent):
        caught_up = history.ingest(source, archive, SESSION, profile)
    before_shrink = inspect_archive(history, storage, archive, 131, offsets[131], offsets)
    require(before_shrink[0] == caught_up, "growth-catch-up")

    file_change(source, b"".join(line(number) for number in range(132, LIMIT + 1)))
    _, rolled_back = synchronized_ingest(history, profile, source, archive, batch, control, "shrink",
                                          caught_up, offsets[LIMIT], offsets[LIMIT - 1])
    require(inspect_archive(history, storage, archive, 131, offsets[131], offsets) == before_shrink,
            "archive-after-rollback")
    require(not list(archive.parent.glob(".archive-*"))
            and not list(archive.parent.glob("*.sqlite3-*")), "rollback-fixtures-residual")

    file_change(source, line(LIMIT))
    rebuild = history.private_dir(batch / "rebuild") / archive.name
    with history.locked(archive.parent):
        retried = history.ingest(source, archive, SESSION, profile)
        unchanged = history.ingest(source, archive, SESSION, profile)
    with history.locked(rebuild.parent):
        fresh = history.ingest(source, rebuild, SESSION, profile)
    primary = inspect_archive(history, storage, archive, LIMIT, offsets[LIMIT], offsets)
    independent = inspect_archive(history, storage, rebuild, LIMIT, offsets[LIMIT], offsets)
    require(retried == unchanged == fresh == primary[0] and primary == independent, "rebuild-parity")
    require(set(p.name for p in control.iterdir()) == {"grow-ready", "grow-done", "shrink-ready", "shrink-done"},
            "unexpected-control-file")
    return {"growth_concurrent": True, "growth_snapshot_rows": 129, "growth_catch_up_rows": 131,
            "incomplete_utf8_deferred": True, "shrink_after_sqlite_writes": True,
            "rolled_back_sqlite_changes": rolled_back, "rollback_reopened_rows": 131,
            "retry_and_rebuild_rows": LIMIT, "exact_rebuild_parity": True,
            "snapshot_bytes": snapshot_size, "final_bytes": offsets[LIMIT], "temporary_empty": True}


def main():
    route_view = require_host()
    if sys.argv[1:]:
        require(len(sys.argv) == 4 and sys.argv[1] == "--writer" and sys.argv[3] in ("grow", "shrink"), "writer-args")
        batch = physical_directory(Path(sys.argv[2]))
        require(batch.parent == SCRATCH and batch.name.startswith("import-"), "writer-batch")
        _, _, history = load_product(install=False)
        return writer(batch, physical_directory(batch / "control"), sys.argv[3], history)
    require(not list(SCRATCH.iterdir()), "scratch-not-new")
    with tempfile.TemporaryDirectory(prefix="import-", dir=SCRATCH) as path:
        result = coordinator(physical_directory(Path(path)))
    require(not list(SCRATCH.iterdir()), "scratch-residual")
    return result | {"proc_ipv4_view": route_view}


if __name__ == "__main__":
    try:
        summary = main()
    except Exception as error:
        # Fixed test labels and exception classes only. No raw database content or paths.
        label = error.args[0] if type(error) is ValueError and error.args else None
        if not acceptable_label(label):
            label = "os-error" if isinstance(error, OSError) else "fixture-error"
        result = {"failure": label}
        if isinstance(error, OSError):
            result.update(errno=error.errno, winerror=getattr(error, "winerror", None))
        print(json.dumps(result, sort_keys=True))
        raise SystemExit(1)
    print(json.dumps(summary, sort_keys=True))
