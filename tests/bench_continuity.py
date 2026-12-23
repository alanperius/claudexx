"""Run with PYTHONPATH set to one release at a time. Never reads an existing store."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import statistics
import tempfile
import threading
import time
import uuid

from codexp_cli import bridge, codexp, history as h
from test_overnight import row, line
from codexp_cli.progress import peak_rss


def metrics(values):
    return {"median": round(statistics.median(values), 5), "min": round(min(values), 5),
            "max": round(max(values), 5)}


def quality(root):
    # Short, known facts interleaved with generated diffs, repeated tool output and a side conversation.
    sid, other = (str(uuid.uuid4()) for _ in range(2))
    fixture = {
        0: ("user", "Goal: preserve compatibility with the sunrise format."),
        1: ("user", "Constraint: keep wire v2."),
        14: ("user", "I prefer PostgreSQL."),
        28: ("assistant", "I suggest using SQLite."),
        45: ("user", "Fictional example: switch to MongoDB."),
        55: ("user", "Rejected: browser storage because the token must stay server-side."),
        63: ("user", "Replace PostgreSQL with MySQL."),
        85: ("user", "Next step: rerun the timeout case."),
    }
    source = root / "projects" / "-synthetic" / (sid + ".jsonl")
    source.parent.mkdir(parents=True)
    records, parent = [], None
    for i in range(90):
        mid = f"step-{i}"
        if i in (38, 68):
            event = row(sid, mid, "system", subtype="compact_boundary", logicalParentUuid=parent)
        elif i == 56:
            event = row(sid, mid, "assistant", [{"type": "tool_use", "name": "Bash",
                                               "id": "test-run", "input": {"command": "npm test"}}], parent)
        elif i == 57:
            log = "generated install output\n" * 150 + "FAILED test_timeout.py\n" + "generated\n" * 500
            event = row(sid, mid, "user", [{"type": "tool_result", "tool_use_id": "test-run",
                                         "is_error": True, "content": log + "842 passed, 3 failed"}], parent)
        else:
            role, text = fixture.get(i, ("assistant", "Generated diff  " + ("+ index lockfile entry\n" * 150)))
            event = row(sid, mid, role, text, parent)
        records.append(event)
        parent = mid
    records.append(row(other, "unrelated", "user", "Use cross-session-canary"))
    source.write_bytes(b"".join(map(line, records)))
    archive = root / "fresh.sqlite3"
    start = time.perf_counter()
    report = h.ingest(source, archive, sid, root)
    with h.read_archive(archive) as db:
        output, numbers, _ = codexp.sample(db, 8000, set())
        refs = {}
        if hasattr(codexp, "continuity"):
            state = codexp.continuity.from_archive(db, numbers)
            refs = state.packet()["refs"]
            rendered = state.render(min(512, 8000 - len(output.encode()) - 1))
            if rendered:
                output = rendered + "\n" + output
    elapsed = time.perf_counter() - start
    targets = ("sunrise", "wire v2", "I prefer PostgreSQL", "I suggest using SQLite",
               "Fictional example", "Rejected: browser storage", "stay server-side", "Replace PostgreSQL with MySQL",
               "FAILED test_timeout.py", "842 passed, 3 failed", "rerun the timeout case")
    misses = [n for n, phrase in enumerate(targets) if phrase not in output]
    assert len(output.encode()) <= 8000 and "cross-session-canary" not in output
    return {"raw": source.stat().st_size, "archive": archive.stat().st_size, "indexed_rows": report["preserved"],
            "selected": len(numbers), "bytes": len(output.encode()), "estimate": (len(output.encode())+2)//3,
            "targets": len(targets), "omissions": misses, "duplicate_ids": len(numbers)-len(set(numbers)),
            "seconds": round(elapsed, 6), "rss": peak_rss(), "refs": refs,
            "generated_lines": output.count("+ index lockfile entry")}


def scale(root):
    profile = root / "synthetic"
    group = profile / "projects" / "-same"
    group.mkdir(parents=True)
    ids = [str(uuid.uuid4()) for _ in range(100)]
    for sid in ids:
        (group / f"{sid}.jsonl").write_bytes(line(row(sid, "start", "user", f"Goal: preserve {sid}")))
    barrier = threading.Barrier(10, timeout=15)

    def transfer(sid):
        barrier.wait()
        archive = root / f"{sid}.sqlite3"
        source = h.find_source(sid, profile)
        first = h.ingest(source, archive, sid, profile)
        with h.read_archive(archive) as db:
            text, numbers, _ = codexp.sample(db, 8000, set())
            assert numbers == [1] and [item for item in ids if item in text] == [sid]
        assert h.ingest(source, archive, sid, profile) == first
        values = []
        for n in range(1, 11):
            start = time.perf_counter()
            with source.open("ab") as file:
                file.write(line(row(sid, str(n), "user", f"Constraint: keep {sid} revision {n}.",
                                    str(n - 1) if n > 1 else "start")))
            report = h.ingest(source, archive, sid, profile)
            with h.read_archive(archive) as db:
                text, selected, _ = codexp.sample(db, 8000, set(numbers), after=n)
                assert [item for item in ids if item in text] == [sid] and selected == [n + 1]
            assert report["preserved"] == n + 1
            numbers += selected
            values.append(time.perf_counter() - start)
        return values

    with ThreadPoolExecutor(max_workers=10) as pool:
        timings = [t for result in pool.map(transfer, ids[:10]) for t in result]
    return {"simultaneous": 10, "sources": len(ids), "increments": len(timings),
            "seconds": metrics(timings), "cross_session": 0, "duplicate_ids": 0}


def pending(root):
    sid, tid = (str(uuid.uuid4()) for _ in range(2))
    state = {"uuid": sid, "thread_id": tid}
    evidence, handles, times = [], [], []
    for n in range(1000):
        evidence.append({"kind": "userMessage", "text": "Synthetic status refresh", "turn": str(n), "item": str(n)})
        start = time.perf_counter()
        packet = bridge.prepare(root, state, root / "binding.json", evidence,
                                ({"id": str(n), "digest": "fixture"}, []), [], push=True)
        times.append(time.perf_counter() - start)
        handles.append(packet["receipt"])
    for n in (0, 31, 32, 127, 498, 995, 999):
        assert bridge.packet(root, sid, handles[n])["records"] == evidence[:n + 1]
    return {"pending_revisions": len(set(handles)), "first_100_s": metrics(times[:100]),
            "last_100_s": metrics(times[-100:]), "elapsed_s": round(sum(times), 4),
            "disk": sum(p.stat().st_size for p in root.iterdir()), "rss": peak_rss()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=["quality", "pending", "scale"])
    parser.add_argument("--repeat", type=int, default=3, choices=[1, 2, 3, 5])
    args = parser.parse_args()
    for _ in range(args.repeat):
        with tempfile.TemporaryDirectory(prefix="cx-synthetic-") as directory:
            result = globals()[args.case](Path(directory).resolve())
            print(json.dumps(result, sort_keys=True), flush=True)
