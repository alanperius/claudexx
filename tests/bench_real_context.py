"""Offline benchmark. No credentials, CLI invocations or inference. See docs/real-context.md."""
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import re
import statistics
import tempfile
import time

from continuity_cases import (LIMIT, SIZES, cases, claude_rows, codex_items, digest, history, question)

TARGETS = ("project", "guard", "zone", "final", "built", "pending", "passed", "failed", "unrun", "next")
LAUNCHER = "/synthetic/codexp"


def size(s):
    return len(s.encode())


def frozen(seed, sizes=SIZES):
    return dict(seed=seed, keys=cases(seed, sizes), sizes=list(sizes))


def pack(db, sid, prior=None):
    """Match the first-message byte reservation, with a fixed launcher and no Git workspace."""
    from codexp_cli import codexp as c, history as h
    prior = prior or {}
    header = c.CLAUDE_EVIDENCE + getattr(c, "EVIDENCE_HEADER",
        " Historical evidence. Current Git state (ownership not inferred): ") + "[]"
    instruction = "" if prior else c.reference(sid, LAUNCHER)
    room = LIMIT - size(header + instruction) - 256
    body, ids, _ = c.sample(db, room, set(prior.get("injected", [])), after=prior.get("last_seq", 0),
                            fingerprints=prior.get("delivered", {}).values())
    summary, state = "", {}
    if hasattr(c, "continuity"):
        numbers = set(ids)
        for group in prior.get("task_state_v1", {}).get("refs", {}).values():
            numbers.update(i for i in group if str(i) in prior["delivered"])
        index = c.continuity.from_archive(db, numbers)
        state["task_state_v1"] = index.packet()
        summary = index.render(min(512, room + 250 - size(body)))
    if summary:
        header += "\n" + summary
    prepared = (instruction + "\n" if instruction else "") + header + "\n\n" + body
    assert len(set(ids)) == len(ids) and size(prepared) <= LIMIT
    return prepared, body, ids, h.markers(db, ids), state


def forward(root, f, events):
    from codexp_cli import delivery, history as h
    sid, other = f["session"], f["adjacent"]
    project = root / "projects" / "-synthetic"
    project.mkdir(parents=True)
    source = project / (sid + ".jsonl")
    adjacent = project / (other + ".jsonl")
    poison = b"".join(claude_rows([("user", "Decision: use " + f["other"] + ".")],
                                  dict(f, session=other)))
    source.write_bytes(b"".join(claude_rows(events, f)) + poison)
    adjacent.write_bytes(poison)
    archive = root / "target.sqlite3"
    neighbor = root / "adjacent.sqlite3"
    start = time.perf_counter_ns()
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        future = pool.submit(h.ingest, adjacent, neighbor, other, root)
        report = h.ingest(source, archive, sid, root)
        future.result()
    with h.read_archive(archive) as db:
        prepared, body, ids, marks, state = pack(db, sid)
        plan = delivery.make_plan(report, f["target"], marks, None, None, digest(prepared))
        delivery.validate(plan, f["target"], db)
        try:
            delivery.validate(plan, other, db)
        except h.TransferError:
            pass
        else:
            raise AssertionError("Wrong thread accepted")
        state.update(uuid=sid, thread_id=f["target"])
        delivery.apply(state, plan)
    elapsed = time.perf_counter_ns() - start
    with h.read_archive(neighbor) as db:
        other_text = pack(db, other)[0]
        assert f["other"] in other_text and f["project"] not in other_text
    delta = [("user", "Update " + f["delta"])]
    with source.open("ab") as out:
        out.writelines(claude_rows(delta, f, len(events)))
    later = time.perf_counter_ns()
    h.ingest(source, archive, sid, root)
    with h.read_archive(archive) as db:
        after, fragment, new_ids, _, _ = pack(db, sid, state)
    inc = time.perf_counter_ns() - later
    assert state["uuid"] == sid and state["thread_id"] == f["target"]
    assert not set(new_ids).intersection(ids) and len(new_ids) == 1
    assert fragment.count(f["delta"]) == 1 and f["other"] not in after
    return prepared, body, elapsed, inc, size(after)


def backward(f, events):
    from codexp_cli import bridge
    start = time.perf_counter_ns()
    seen = set()
    records, items = [], []
    turn = 1
    for item in codex_items(events):
        if items and item["type"] == "userMessage":
            records.extend(bridge.normalized(dict(id=f"t{turn}", items=items), seen))
            items = []
            turn += 1
        items.append(item)
    records.extend(bridge.normalized(dict(id=f"t{turn}", items=items), seen))
    assert turn > 1
    value = dict(records=records, source=f["session"], receipt=f["receipt"], verified_projects=[])
    prepared = bridge.render(value, initial=True, limit=LIMIT, launcher=LAUNCHER)
    elapsed = time.perf_counter_ns() - start
    ids = [int(x[1:].split()[0]) for x in prepared.splitlines() if x.startswith("#")]
    assert len(ids) == len(set(ids)) and all(0 < i <= len(records) for i in ids)
    assert f["session"] in prepared and f["receipt"] in prepared and size(prepared) <= LIMIT
    later = time.perf_counter_ns()
    items = list(codex_items([("user", "Update " + f["delta"])], len(events)))
    new_rows = bridge.normalized(dict(id=f"t{turn+1}", items=items), seen)
    after = bridge.render(dict(value, records=new_rows), initial=True, limit=LIMIT, launcher=LAUNCHER)
    inc = time.perf_counter_ns() - later
    assert len(new_rows) == 1 and after.count(f["delta"]) == 1 and f["other"] not in after
    return prepared, "\n".join(x for x in prepared.splitlines() if x.startswith("#")), elapsed, inc, size(after)


def labels(prepared, body, f, direction):
    """Audit visible decisions, separately from bare mentions and from local state."""
    header = next((s for s in prepared.splitlines() if s.startswith("Task state v1. ")), None)
    if not header:
        return dict(confirmed_visible=0, wrong_confirmation=0, independent_confirmation=0, unshown_confirmed=0)
    if "Historical evidence only." in header:
        refs = json.loads(header[header.index("{"):]).get("confirmed", [])
    else:
        refs = []
        for token in header.split():
            fields, _, nums = token.partition("=")
            if "confirmed" in fields.split("/"):
                refs = [int(x) for x in nums.split(",")]
    visible = {}
    if direction == "forward":
        rows = re.finditer(r"^\[(\d+) · [^\n]+\]\n(.+?)(?=^\[\d+ · |\Z)", body, re.M | re.S)
        visible.update((int(m[1]), m[2]) for m in rows)
    else:
        visible.update((int(i), text) for i, text in re.findall(r"^#(\d+) (.+)", body, re.M))
    linked = [visible[i] for i in refs if i in visible]
    correct = sum(f["final"] in text for text in linked)
    wrong = sum(f["final"] not in text and any(f[k] in text for k in ("old", "middle", "preference", "proposal"))
                for text in linked)
    return dict(confirmed_visible=correct, wrong_confirmation=wrong, unshown_confirmed=len(refs)-len(linked),
                independent_confirmation=len(linked)-correct-wrong)


def assess(f, body):
    # Literal mentions measure available evidence, not the model's interpretation.
    found = [k for k in TARGETS if f[k] in body]
    missed = [k for k in TARGETS if k not in found]
    reasons = [(f["old"], ("perde a ordem", "drops ordering")),
               (f["middle"], ("gera duplicatas", "replays duplicates"))]
    noise = [line for line in body.replace("\\n", "\n").splitlines()
             if "generated package manifest" in line or "test cache warm" in line]
    return dict(found=found, missed=missed, decision=f["final"] in body,
                constraints=sum(f[k] in body for k in ("zone", "guard")),
                obsolete=sum(f[k] in body for k in ("old", "middle")),
                rejection_reasons=sum(any(name in line and any(r in line for r in phrases)
                                          for line in body.splitlines()) for name, phrases in reasons),
                correction=any(f["middle"] in line and f["final"] in line for line in body.splitlines()),
                noise=len(noise),
                duplicates=len(noise)-len(set(noise)))


def execute(name, f, repeats, holdout=False):
    from codexp_cli.progress import peak_rss
    lang, family, k = name.split("-")
    events = history(name, f, holdout)
    n = sum(size(s) for _, s in events)
    assert n == 3000 * int(k)
    output = {}
    for direction in ("forward", "return"):
        samples, increments, peaks = [], [], []
        previous = None
        for trial in range(repeats):
            with tempfile.TemporaryDirectory() as work:
                args = forward(Path(work).resolve(), f, events) if direction == "forward" else backward(f, events)
            prepared, body, elapsed, inc, delta_bytes = args
            assert f["other"] not in prepared and f["delta"] not in prepared
            assert size(question(lang, prepared)) <= 8000
            current = (digest(prepared), digest(body), delta_bytes)
            assert previous in (None, current)
            previous = current
            samples.append(elapsed / 1e6)
            increments.append(inc / 1e6)
            peaks.append(peak_rss())
        output[direction] = dict(assess(f, body), **labels(prepared, body, f, direction),
                                 source_bytes=n, source_estimate=n//3,
                                 bytes=size(prepared), estimated=(size(prepared)+2)//3,
                                 context_sha=digest(prepared), delta_bytes=delta_bytes,
                                 median_ms=statistics.median(samples), min_ms=min(samples), max_ms=max(samples),
                                 incremental_ms=statistics.median(increments), peak_rss=max(peaks),
                                 compactions=sum(role == "compact" for role, _ in events))
    return output


def prompt(case, facts, direction, holdout=False):
    """Return one bounded user message. Never append grading data."""
    events = history(case, facts, holdout)
    if direction == "forward":
        with tempfile.TemporaryDirectory() as work:
            prepared = forward(Path(work).resolve(), facts, events)[0]
    elif direction == "return":
        prepared = backward(facts, events)[0]
    else:
        raise ValueError("Unknown direction")
    text = question(case.split("-")[0], prepared)
    assert size(text) <= 8000 and facts["other"] not in text and facts["delta"] not in text
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("freeze", "run", "prompt"))
    parser.add_argument("key", type=Path)
    parser.add_argument("--seed", default="examples-2026")
    parser.add_argument("--sha256")
    parser.add_argument("--repeat", type=int, default=3, choices=(1, 3, 5))
    parser.add_argument("--holdout", action="store_true")
    parser.add_argument("--case")
    parser.add_argument("--direction", choices=("forward", "return"))
    args = parser.parse_args()
    if args.stage == "prompt" and not (args.case and args.direction):
        parser.error("Pass --case and --direction for a single message")
    if args.stage != "prompt" and (args.case or args.direction):
        parser.error("Use --case and --direction only with prompt")
    if not __debug__:
        raise RuntimeError("Enable assertions")
    if args.stage == "freeze":
        raw = json.dumps(frozen(args.seed), sort_keys=True, indent=2) + "\n"
        with args.key.open("x", encoding="utf-8", newline="\n") as out:
            out.write(raw)
        print(digest(raw))
        return
    if os.environ.get("CLAUDEXX_ISOLATED_TEST") != "1":
        raise RuntimeError("Use a disposable home and temp directory")
    raw = args.key.read_bytes().decode()
    assert digest(raw) == args.sha256
    manifest = json.loads(raw)
    assert manifest == frozen(manifest["seed"])
    if args.stage == "prompt":
        if args.case not in manifest["keys"]:
            parser.error("Unknown case")
        import sys
        text = prompt(args.case, manifest["keys"][args.case], args.direction, args.holdout)
        sys.stdout.buffer.write(text.encode())
        return
    for case, facts in manifest["keys"].items():
        result = execute(case, facts, args.repeat, args.holdout)
        print(json.dumps({"case": case, **result}, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
