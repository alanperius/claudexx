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


LIMIT = 8_000


def size(text):
    return len(text.encode("utf-8"))


def estimate(n):
    return (n + 2) // 3


def measure(db, targets, limit=LIMIT, *, inspect=None):
    """Split the original benchmark sample. The index cannot supply a hit."""
    excerpts, numbers, _ = codexp.sample(db, limit, set())
    refs, rendered = {}, ""
    if hasattr(codexp, "continuity"):
        state = codexp.continuity.from_archive(db, numbers)
        refs = state.packet()["refs"]
        rendered = state.render(max(0, min(512, limit - size(excerpts) - 1)))
    if inspect is not None:
        inspect(rendered, excerpts)
    prefix = rendered + "\n" if rendered else ""
    total = size(prefix + excerpts)
    assert total == size(rendered) + bool(prefix) + size(excerpts) <= limit
    assert "cross-session-canary" not in excerpts and len(numbers) == len(set(numbers))
    # Count the first occurrence of each expected phrase, with no overlapping spans.
    spans, misses = [], []
    for i, phrase in enumerate(targets):
        start = excerpts.find(phrase)
        if start < 0:
            misses.append(i)
        else:
            spans.append((start, start + len(phrase)))
    spans.sort()
    assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))
    return {"selected": len(numbers), "ids": numbers, "duplicate_ids": len(numbers)-len(set(numbers)),
            "bytes": total, "estimate": estimate(total), "excerpt_bytes": size(excerpts),
            "excerpt_estimate": estimate(size(excerpts)), "index_bytes": size(rendered),
            "separator_bytes": int(bool(prefix)), "index_estimate_delta": estimate(total)-estimate(size(excerpts)),
            "target_bytes": sum(size(excerpts[a:b]) for a, b in spans),
            "targets": len(targets), "omissions": misses, "refs": refs,
            "generated_lines": excerpts.count("+ index lockfile entry")}


# A None entry denotes a real JSONL compaction boundary in the synthetic history.
CASES = {
    "short": [
        ("user", "Please check the toolbar spacing."),
        ("assistant", "The left inset is eight pixels."),
    ],
    "pt": [
        ("user", "Objetivo: migrar as consultas."),
        ("user", "Eu prefiro PostgreSQL."),
        ("assistant", "Sugiro trocar para MySQL."),
        ("user", "Exemplo fictício: neste teste usamos MySQL."),
        ("user", "Restrição: manter as chaves antigas."),
        ("user", "Próximo passo: revisar os índices."),
    ],
    "en": [
        ("user", "Goal: preserve the offline importer."),
        ("user", "Decision: use PostgreSQL."),
        ("assistant", "I suggest MariaDB."),
        ("user", "Replace PostgreSQL with MySQL."),
        ("user", "Replace MySQL with SQLite."),
        ("user", "Open question: can a tablet load the archive?"),
    ],
    "tasks": [
        ("user", "Objetivo: manter a fila de entregas."),
        ("user", "Decidimos usar Redis."),
        ("user", "Restrição: nenhuma chamada externa."),
        None,
        ("user", "Goal: upgrade the reporting database."),
        ("user", "I prefer PostgreSQL."),
        ("assistant", "I suggest using MongoDB."),
        None,
        ("user", "Vamos abandonar PostgreSQL e utilizar MySQL."),
        ("user", "Next step: check both workloads."),
    ],
    "quoted": [
        ("user", "Decision: use SQLite."),
        None,
        ("user", '"Replace SQLite with PostgreSQL."'),
        ("assistant", "Replace SQLite with MySQL."),
        ("user", "Replace SQLite with MySQL if approved."),
        ("user", "Bloqueio: falta aprovação."),
    ],
    "diff": [
        ("user", "Goal: preserve the uploader."),
        ("assistant", "Build diff\n" + "+ index lockfile entry\n" * 250),
        ("user", "Rejected: retrying writes because a commit may already exist."),
        None,
        ("user", "Next step: inspect the receipt."),
    ],
}


def conversation(name, sid, other, *, cases=CASES):
    events, targets, parent = [], [], None
    for i, message in enumerate(cases[name], 1):
        mid = f"step-{i}"
        if message is None:
            event = row(sid, mid, "system", subtype="compact_boundary", logicalParentUuid=parent)
        else:
            role, text = message
            event = row(sid, mid, role, text, parent)
            if not text.startswith("Build diff\n"):
                targets.append(text)
        events.append(event)
        parent = mid
    events.append(row(other, "unrelated", "user", "Use cross-session-canary"))
    return events, targets


def comparisons(root):
    results = {}
    for name in CASES:
        case = root / name
        sid, other = (str(uuid.uuid4()) for _ in range(2))
        source = case / "projects" / "-synthetic" / (sid + ".jsonl")
        source.parent.mkdir(parents=True)
        events, targets = conversation(name, sid, other)
        source.write_bytes(b"".join(map(line, events)))
        archive = case / "fresh.sqlite3"
        h.ingest(source, archive, sid, case)
        with h.read_archive(archive) as db:
            results[name] = measure(db, targets)
    return results


def quality(root, *, inspect=None):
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
    targets = ("sunrise", "wire v2", "I prefer PostgreSQL", "I suggest using SQLite",
               "Fictional example", "Rejected: browser storage", "stay server-side", "Replace PostgreSQL with MySQL",
               "FAILED test_timeout.py", "842 passed, 3 failed", "rerun the timeout case")
    with h.read_archive(archive) as db:
        result = measure(db, targets, inspect=inspect)
    return dict(result, raw=source.stat().st_size, archive=archive.stat().st_size,
                indexed_rows=report["preserved"], seconds=round(time.perf_counter()-start, 6), rss=peak_rss())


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
    parser.add_argument("case", choices=["quality", "comparisons", "pending", "scale"])
    parser.add_argument("--repeat", type=int, default=3, choices=[1, 2, 3, 5])
    args = parser.parse_args()
    for _ in range(args.repeat):
        with tempfile.TemporaryDirectory(prefix="cx-synthetic-") as directory:
            result = globals()[args.case](Path(directory).resolve())
            print(json.dumps(result, sort_keys=True), flush=True)
