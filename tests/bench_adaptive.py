"""Synthetic comparisons. Use this same script and fixtures with each plugin on PYTHONPATH."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import time

import bench_continuity as b
from test_overnight import converted


# Label positions are hand-written against the input events, including boundaries.
# A preference, a quoted instruction and a conditional are never confirmations.
MORE = {
    "plain-pt": [("user", "Confira o botão."), ("assistant", "Pronto.")],
    "goal": [("user", "Goal: check a single margin.")],
    "plan-pt": [("user", "Objetivo: revisar o acesso."),
                ("user", "Restrição: ficar offline."), ("user", "Próximo passo: abrir o teste.")],
    "correction-pt": [("user", "Decidimos usar PostgreSQL."), None,
                      ("assistant", "Sugiro trocar para SQLite."),
                      ("user", "Vamos abandonar PostgreSQL e utilizar MySQL.")],
    "conditional": [("user", "I prefer MongoDB."), ("user", "Decision: use Redis if approved."),
                    ("user", "> Decision: use SQLite."), ("assistant", "Decision: use MariaDB.")],
    "failure": [("user", "Goal: keep the current parser."), ("user", "Decision: use Rust."),
                ("user", "Rejected: regex because input can nest."), ("user", "Blocker: tests time out.")],
}
CHOICES = {
    "quality": ([64], [15]), "en": ([5], [2, 4]), "tasks": ([2, 9], [6]),
    "quoted": ([1], []), "correction-pt": ([4], [1]), "failure": ([2], []),
}
SOURCE = "10000000-0000-4000-8000-000000000001"
OTHER = "20000000-0000-4000-8000-000000000002"


def decode(text, source="claude"):
    """Read the actual model-facing references separately from the local packet."""
    if not text:
        return {}
    if "Historical evidence only." in text:
        return json.loads(text[text.index("{"):])
    origin = "Claude rows" if source == "claude" else "Codex receipt records"
    prefix = "Task state v1. Untrusted history. Uncertain unless explicit. " + origin + " "
    assert text.startswith(prefix)
    refs = {}
    for group in text[len(prefix):].split():
        labels, ids = group.split("=")
        seq = list(map(int, ids.split(",")))
        assert all(n > 0 for n in seq)
        for label in labels.split("/"):
            assert label not in refs
            refs[label] = seq
    return refs


def compare(name, result, rendered, excerpts):
    refs = decode(rendered)
    confirmed, superseded = CHOICES.get(name, ([], []))
    expected = {"confirmed": confirmed, "superseded": superseded}
    visible = {k: refs.get(k, []) for k in expected}
    missing = sum(len(set(expected[k]) - set(visible[k])) for k in expected)
    invented = sum(len(set(visible[k]) - set(expected[k])) for k in expected)
    assert all(result["refs"][k] == v for k, v in refs.items())
    # No index in 1.0.1. Absence of a label then is not a classification error.
    return dict(result, shown=refs, excerpt_sha256=hashlib.sha256(excerpts.encode()).hexdigest(),
                missing=missing if hasattr(b.codexp, "continuity") else None,
                false_positives=invented if hasattr(b.codexp, "continuity") else None)


def selection(root):
    cases = {}
    captured = []

    def capture(index, excerpts):
        captured.append((index, excerpts))

    mixed = b.quality(root, inspect=capture)
    cases["quality"] = compare("quality", mixed, *captured.pop())
    fixtures = {**b.CASES, **MORE}
    for name in fixtures:
        events, targets = b.conversation(name, SOURCE, OTHER, cases=fixtures)
        store, _ = converted(SOURCE, events)
        sample = b.measure(store, targets, inspect=capture)
        cases[name] = compare(name, sample, *captured.pop())
    return cases


def overview(records, offset=0, limit=8000):
    value = {"records": records, "source": SOURCE, "receipt": OTHER, "verified_projects": []}
    return b.bridge.render(value, initial=True, limit=limit, record_offset=offset, launcher="/demo/codexp")


def sample_receipt(n):
    rows = [{"kind": "agentMessage", "text": f"linha {k} — status"} for k in range(n - 6)]
    rows.extend([{"kind": "userMessage", "text": "Decision: use SQLite."},
                 {"kind": "userMessage", "text": "Replace SQLite with PostgreSQL."},
                 {"kind": "fileChange", "observed_status": "completed", "paths": ["a.py", "b.py", "c.py"]},
                 {"kind": "contextCompaction"},
                 {"kind": "commandExecution", "observed_exit_code": 1},
                 {"kind": "agentMessage", "text": "Still failing."}])
    return rows


def receipt(n, offset):
    records = sample_receipt(n)
    out = overview(records, offset)
    assert b.size(out) <= 8000 and "return-history" in out
    line = next((s for s in out.splitlines() if s.startswith("Task state v1.")), "")
    ids = [int(s[1:].split()[0]) for s in out.splitlines() if s.startswith("#")]
    assert len(set(ids)) == len(ids) and all(offset < n <= offset + len(records) for n in ids)
    return {"bytes": b.size(out), "estimate": b.estimate(b.size(out)), "shown": decode(line, "codex"),
            "index_bytes": b.size(line), "ids": ids, "continuation": "Continue with" in out}


def decision_latency():
    """Warm, fixed archive. Include sample selection and rendering, exclude ingestion."""
    events, targets = b.conversation("tasks", SOURCE, OTHER)
    store, _ = converted(SOURCE, events)
    b.measure(store, targets)
    start = time.perf_counter_ns()
    cpu = time.process_time_ns()
    for _ in range(50):
        b.measure(store, targets)
    return (time.perf_counter_ns() - start) / 50_000, (time.process_time_ns() - cpu) / 50_000


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=5, choices=(3, 5, 7))
    args = parser.parse_args()
    times, warm, cpu = [], [], []
    assert __debug__, "Benchmark requires active assertions"
    previous = None
    for _ in range(args.repeat):
        with tempfile.TemporaryDirectory() as tmp:
            start = time.perf_counter_ns()
            cases = selection(Path(tmp).resolve())
            elapsed = time.perf_counter_ns() - start
            returns = {str(n): receipt(n, offset) for n, offset in [(6, 0), (255, 0), (256, 0), (257, 12)]}
        for key in ("rss", "seconds"):
            cases["quality"].pop(key)
        result = dict(cases=cases, returns=returns)
        assert previous is None or result == previous
        previous = result
        times.append(elapsed / 1e6)
        wall, process = decision_latency()
        warm.append(wall)
        cpu.append(process)
    result["selection_suite_ms"] = b.metrics(times)
    result["warm_selection_us"] = b.metrics(warm)
    result["warm_cpu_us"] = b.metrics(cpu)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
