"""Private cross-platform receipt contention fixture. No agents or real profiles."""

import contextlib
import errno
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import secrets
import shutil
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
LABELS = tuple(f"a-{index:02d}" for index in range(10)) + ("b-00", "b-01")
STEPS = 8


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
    require(ROOT.parent == parent and re.fullmatch(r"cx-contention[.][a-zA-Z0-9]{8}", ROOT.name),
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


def identity(label):
    require(label in LABELS, "worker-label")
    realm, number = label.split("-")
    ordinal = int(number)
    return realm, str(uuid.UUID(int=1000 + ordinal)), str(uuid.UUID(int=(2000 if realm == "a" else 3000) + ordinal))


def configure_label(batch, label, api, *, create=False):
    _, codexp, history = api
    realm, source, thread = identity(label)
    profile = physical_directory(batch / f"profile-{realm}")
    workspace = physical_directory(batch / "workspace")
    os.environ.update(CLAUDE_CONFIG_DIR=str(profile), CODEXP_HOME=str(batch / "state"),
                      CODEXP_WORKSPACE=str(workspace))
    codexp.configure(profile=profile, write=create)
    require(history.ROOT.parent == batch / "state" / "profiles" and history.PROFILE == profile,
            "profile-namespace")
    sessions = history.ROOT / "sessions"
    directory = sessions / source
    if create:
        history.private_dir(sessions)
        history.private_dir(directory)
    with (history.win.private_root(directory) if history.win else
          contextlib.nullcontext(history.private(directory, directory=True))):
        pass
    return directory, source, thread


def evidence(label, count, *, abandoned=False):
    data = [{"kind": "userMessage", "text": f"Fictitious {label} transfer {index + 1}."} for index in range(count)]
    if abandoned:
        data[-1] = {"kind": "agentMessage", "text": "Fictitious abandoned writer update."}
    return data


def prepare(bridge, directory, source, thread, data):
    binding = directory / "binding.json"
    state = json.loads(binding.read_bytes())
    require(state["uuid"] == source and state["thread_id"] == thread and "return_checkpoint" not in state,
            "binding-identity")
    return bridge.prepare(directory, state, binding, data, (None, []), [], push=True)


def checked_pending(bridge, directory, source, thread, expected):
    state = json.loads((directory / "binding.json").read_bytes())
    packet = bridge.pending_packet(directory, state)
    require(state["uuid"] == source and state["thread_id"] == thread and packet["thread"] == thread
            and packet["records"] == expected and "return_checkpoint" not in state
            and state["next_prompt_receipt"] == state["resume_receipt"] == packet["receipt"],
            "pending-recovery")
    require(bridge.archived_packet(directory, source, packet["receipt"]) == packet, "readback")
    return packet


def worker(batch, role, label, api):
    bridge, _, history = api
    physical_directory(batch)
    control = physical_directory(batch / "control")
    directory, source, thread = configure_label(batch, label, api)
    if role == "parallel":
        mark(control, f"{label}-ready", {"pid": os.getpid()})
        wait_mark(control, "go", timeout=15)
        for turn in range(1, STEPS + 1):
            with history.locked(directory, wait=8):
                value = prepare(bridge, directory, source, thread, evidence(label, turn))
                require(checked_pending(bridge, directory, source, thread, evidence(label, turn)) == value,
                        "parallel-publish")
        return {"role": role, "writes": STEPS}
    require(label == "a-00" and role in ("abandon", "recover"), "worker-role")
    if role == "abandon":
        write = history.atomic_json
        binding = directory / "binding.json"

        def pause_before_binding(path, state):
            if path != binding:
                write(path, state)
                return
            receipt = state["return_pending"]["receipt"]
            value = bridge.archived_packet(directory, source, receipt)
            require(value["records"] == evidence(label, STEPS + 1, abandoned=True), "abandoned-archive")
            require((directory / f"{receipt}.return.json").is_file(), "abandoned-materialized")
            mark(control, "abandon-paused", {"pid": os.getpid(), "receipt": receipt, "stage": "before-binding"})
            wait_mark(control, "never-release", timeout=15)

        with history.locked(directory, wait=8), patch.object(history, "atomic_json", side_effect=pause_before_binding):
            prepare(bridge, directory, source, thread, evidence(label, STEPS + 1, abandoned=True))
        raise ValueError("abandoned-writer-returned")

    def record_wait():
        mark(control, "recover-waiting", {"pid": os.getpid(), "stage": "waiting-for-lock"})

    with history.locked(directory, wait=12, on_wait=record_wait):
        checked_pending(bridge, directory, source, thread, evidence(label, STEPS))
        records = evidence(label, STEPS + 1)
        value = prepare(bridge, directory, source, thread, records)
        delta_count = len(list(directory.glob("*.return-delta.json")))
        require(prepare(bridge, directory, source, thread, records) == value
                and len(list(directory.glob("*.return-delta.json"))) == delta_count, "retry-reused-receipt")
        require(checked_pending(bridge, directory, source, thread, records) == value, "recovery-readback")
        return {"role": role, "writes": 1}


def stop_own(process):
    if process.poll() is None:
        process.kill()
        process.wait(timeout=4)


def spawn(stack, processes, control, batch, role, label):
    out = stack.enter_context(tempfile.TemporaryFile(dir=control))
    err = stack.enter_context(tempfile.TemporaryFile(dir=control))
    args = [sys.executable, "-IB", __file__, "--worker", str(batch), role, label]
    process = subprocess.Popen(args, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
    processes.append(process)
    stack.callback(stop_own, process)
    return SimpleNamespace(process=process, stdout=out, stderr=err)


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


def snapshot(directory):
    binding = (directory / "binding.json").read_bytes()
    checksums = {path.name: fingerprint(path) for path in directory.glob("*.return*.json")}
    return binding, checksums


def coordinator(batch, api, processes):
    bridge, _, history = api
    control = history.private_dir(batch / "control")
    for name in ("profile-a", "profile-b", "workspace"):
        history.private_dir(batch / name)
    links = {}
    deadline = time.monotonic() + 42

    def remaining(limit):
        return max(0, min(limit, deadline - time.monotonic()))

    for label in LABELS:
        directory, source, thread = configure_label(batch, label, api, create=True)
        binding = directory / "binding.json"
        history.atomic_json(binding, {"uuid": source, "thread_id": thread, "cwd": str(batch / "workspace")})
        links[label] = (directory, source, thread)
    require(len({directory for directory, _, _ in links.values()}) == len(LABELS), "distinct-directories")
    require(links["a-00"][1] == links["b-00"][1] and links["a-01"][1] == links["b-01"][1]
            and links["a-00"][2] != links["b-00"][2], "repeated-source-control")
    require(len({links[label][0].parent for label in LABELS if label.startswith("a-")}) == 1,
            "same-profile-parent")

    with contextlib.ExitStack() as stack:
        cohort = [spawn(stack, processes, control, batch, "parallel", label) for label in LABELS]
        observed = [wait_mark(control, f"{label}-ready", [item.process for item in cohort], timeout=remaining(10))
                    for label in LABELS]
        require(observed == [{"pid": item.process.pid} for item in cohort]
                and len({row["pid"] for row in observed}) == len(LABELS)
                and all(item.process.poll() is None for item in cohort), "parallel-start-barrier")
        mark(control, "go", {"count": len(cohort)})
        for item in cohort:
            finish(item, {"role": "parallel", "writes": STEPS}, timeout=remaining(15))

    archived = {}
    packets = {}
    for label, (directory, source, thread) in links.items():
        packets[label] = checked_pending(bridge, directory, source, thread, evidence(label, STEPS))
        files = list(directory.glob("*.return-delta.json"))
        contents = [bridge.archived_packet(directory, source, path.name.removesuffix(".return-delta.json"))
                    for path in files]
        contents.sort(key=lambda item: len(item["records"]))
        require(len(contents) == STEPS and all(item["thread"] == thread and item["records"] == evidence(label, index)
                    for index, item in enumerate(contents, 1)), "cohort-history")
        archived[label] = snapshot(directory)
    require(archived["a-00"] != archived["b-00"] and packets["a-00"]["receipt"] != packets["b-00"]["receipt"],
            "repeated-uuid-isolation")
    try:
        dir_a, source_a, _ = links["a-00"]
        bridge.archived_packet(dir_a, source_a, packets["b-00"]["receipt"])
    except FileNotFoundError:
        pass
    else:
        raise ValueError("cross-profile-read")

    directory, source, thread = links["a-00"]
    with contextlib.ExitStack() as stack:
        paused = spawn(stack, processes, control, batch, "abandon", "a-00")
        abandoned = wait_mark(control, "abandon-paused", [paused.process], timeout=remaining(10))
        require(abandoned["pid"] == paused.process.pid and abandoned["stage"] == "before-binding",
                "abandoned-witness")
        abandoned_id = abandoned["receipt"]
        require((directory / "binding.json").read_bytes() == archived["a-00"][0], "binding-moved-before-commit")
        recovered = spawn(stack, processes, control, batch, "recover", "a-00")
        blocked = wait_mark(control, "recover-waiting", [paused.process, recovered.process], timeout=remaining(10))
        require(blocked == {"pid": recovered.process.pid, "stage": "waiting-for-lock"}
                and paused.process.poll() is None and recovered.process.poll() is None, "real-lock-contention")
        require((directory / "binding.json").read_bytes() == archived["a-00"][0], "binding-moved-under-lock")
        # Only the owned writer handle is killed, after proving its exact stage.
        paused.process.kill()
        require(paused.process.wait(timeout=remaining(4)) != 0, "abandoned-writer-exit")
        finish(recovered, {"role": "recover", "writes": 1}, timeout=remaining(15))

    active = checked_pending(bridge, directory, source, thread, evidence("a-00", STEPS + 1))
    require(active["receipt"] != abandoned_id
            and bridge.archived_packet(directory, source, abandoned_id)["records"] == evidence("a-00", STEPS + 1, abandoned=True)
            and bridge.archived_packet(directory, source, packets["a-00"]["receipt"]) == packets["a-00"],
            "orphan-preserved-and-inactive")
    require(abandoned_id not in bridge.live_receipts(json.loads((directory / "binding.json").read_bytes())),
            "orphan-selector")
    with history.locked(directory):
        binding = directory / "binding.json"
        current = json.loads(binding.read_bytes())
        require(bridge.acknowledge(current, binding, active), "explicit-ack")
        require(current["return_checkpoint"]["last_receipt"] == active["receipt"]
                and not any(key in current for key in ("return_pending", "next_prompt_receipt", "resume_receipt")),
                "ack-state")
    require(all(fingerprint(directory / name) == digest for name, digest in archived["a-00"][1].items()
                if name.endswith(".return-delta.json")), "previous-delta-changed")
    require(bridge.archived_packet(directory, source, abandoned_id)["records"] == evidence("a-00", STEPS + 1, abandoned=True),
            "abandoned-receipt-changed")
    require(all(snapshot(links[label][0]) == archived[label] for label in LABELS if label != "a-00"),
            "foreign-binding-or-packet-changed")
    return {"concurrent_workers": len(LABELS), "same_profile_links": 10, "duplicate_uuid_links": 2,
            "parallel_publications": len(LABELS) * STEPS, "lock_wait_observed": True,
            "owned_writer_interrupted": True, "orphan_readable_inactive": True, "retry_idempotent": True,
            "explicit_ack_isolated": True, "agent_processes": False, "clipboard": False}


def main():
    proc_route_view = require_host()
    child = len(sys.argv) > 1
    api = load_product(install=not child)
    if child:
        require(len(sys.argv) == 5 and sys.argv[1] == "--worker", "worker-arguments")
        batch = Path(sys.argv[2]).absolute()
        require(batch.parent == SCRATCH and re.fullmatch(r"pressure-[0-9a-f]{16}", batch.name), "worker-root")
        print(json.dumps(worker(batch, sys.argv[3], sys.argv[4], api)))
        return 0
    _, _, history = api
    batch = SCRATCH / ("pressure-" + secrets.token_hex(8))
    require(not os.path.lexists(batch), "cohort-root-reused")
    history.private_dir(batch)
    processes = []
    try:
        result = coordinator(batch, api, processes)
    finally:
        if all(process.poll() is not None for process in processes):
            require(all(not entry.is_symlink() and not getattr(entry.lstat(), "st_file_attributes", 0) & 0x400
                        for entry in batch.rglob("*")), "cleanup-link")
            shutil.rmtree(batch)
    require(not any(SCRATCH.iterdir()), "private-temp-not-empty")
    print(json.dumps(result | {"private_temp_empty": True, "proc_ipv4_view": proc_route_view}))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        label = str(error)
        if not isinstance(error, ValueError) or not acceptable_label(label):
            label = type(error).__name__
        print(json.dumps({"failure": label}))
        raise SystemExit(1) from None
