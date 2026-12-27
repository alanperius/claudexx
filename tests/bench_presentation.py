"""Offline overview comparisons. Use the same runner with each plugin on PYTHONPATH."""

import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import time

from codexp_cli import bridge
import bench_real_context as study
from continuity_cases import cases as keys, history
from presentation_cases import cases


# These variants operate on an already admitted beta.2 view. No new history
# can enter a packet just because the original rows take fewer bytes to show.
LABELS = {
    "confirmed": "user choice", "superseded": "earlier user statement",
    "constraint": "user constraint", "preference": "user preference",
    "rejected": "user rejection", "next": "user next step", "goal": "user goal",
}
CUES = {**{k: "userMessage" for k in (*LABELS.values(), "user")},
        "agent report": "agentMessage", "agent proposal": "agentMessage", "plan text": "plan"}
SECTIONS = ("User choices", "Constraints", "Earlier choices and rejections",
            "Commands", "Agent reports", "Other history")
ROW = re.compile(r"^#([0-9]+) (.*)$")


def unpack(view):
    refs, rows, prefix, suffix = {}, {}, [], []
    for line in view.split("\n"):
        m = ROW.match(line)
        if m:
            index = int(m[1])
            assert index not in rows
            rows[index] = m[2]
        else:
            if line.startswith("Task state v1. Untrusted history."):
                for group, nums in re.findall(r"([a-z_/]+)=([0-9,]+)", line):
                    for label in group.split("/"):
                        refs[label] = list(map(int, nums.split(",")))
            (suffix if rows else prefix).append(line)
    return refs, rows, prefix, suffix


def decoded(raw):
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None  # The exact partial excerpt must survive.


def section(record, fields):
    if not record:
        return 5
    if "confirmed" in fields:
        return 0
    if "constraint" in fields:
        return 1
    if fields.intersection(("superseded", "rejected")):
        return 2
    return {"commandExecution": 3, "agentMessage": 4, "plan": 4}.get(record["kind"], 5)


def cue(record, fields):
    kind = record["kind"]
    if kind == "userMessage":
        return next((v for k, v in LABELS.items() if k in fields), "user")
    if kind == "agentMessage":
        return "agent proposal" if "proposal" in fields else "agent report"
    return "plan text" if kind == "plan" else None


def project(row, fields, number, shared):
    item = row.copy()
    tag = cue(item, fields)
    if tag and "text" in item:
        item.pop("kind")
        item = {tag: item.pop("text"), **item}
    if shared is not None and item.get("kind") == "commandExecution" and (
            item.get("observed_exit_code") == 0 and item.get("observed_status") == "completed"
            and len(item.get("observed_test_output", "")) >= 96):
        key = json.dumps({k: v for k, v in item.items() if k != "item"}, sort_keys=True)
        other = shared.setdefault(key, number)
        if other != number:
            del item["observed_test_output"]
            item["same displayed output as"] = other
    return item


def layout(original, strategy):
    if strategy == "A":
        return original
    refs, rows, prefix, suffix = unpack(original)
    if not refs:
        return original
    if strategy == "E" and not set(refs).intersection(("confirmed", "superseded", "rejected", "failure")):
        return original
    grouped = strategy in ("B", "D")
    sections = defaultdict(list)
    shared = {} if strategy == "E" else None
    for number, raw in rows.items():
        fields = {k for k, v in refs.items() if number in v}
        record = decoded(raw)
        group = section(record, fields) if grouped else 0
        if record:
            item = record if strategy == "B" else project(record, fields, number, shared)
            raw = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
        sections[group].append(f"#{number} {raw}")
    out = list(prefix)
    for i, block in sorted(sections.items()):
        if grouped:
            out.append(SECTIONS[i])
        out.extend(block)
    text = "\n".join(out + suffix)
    return text if study.size(text) <= study.size(original) else original


def recover(rows):
    result = {}
    for number, raw in rows.items():
        row = decoded(raw)
        if not row:
            result[number] = raw
            continue
        if "same displayed output as" in row:
            prior = result[row.pop("same displayed output as")]
            assert prior["turn"] == row["turn"] and prior["item"] != row["item"]
            if "literal unit" in row:
                assert row.pop("literal unit") * row.pop("copies") == prior["observed_test_output"]
            row["observed_test_output"] = prior["observed_test_output"]
        row.pop("prior heading", None)
        if "kind" not in row:
            tag, = CUES.keys() & row.keys()
            row["kind"] = CUES[tag]
            row["text"] = row.pop(tag)
        result[number] = row
    return result


def metrics(view, baseline=None):
    refs, rows, prefix, suffix = unpack(view)
    payload = recover(rows)
    if baseline is not None:
        orig_refs, orig_rows, before, after = unpack(baseline)
        assert orig_refs == refs and payload == recover(orig_rows)
        assert set(rows) == set(orig_rows) and prefix[:len(before)] == before
        assert not after or suffix[-len(after):] == after
        assert study.size(view) <= study.size(baseline)
    visible = [n for n in rows if n in refs.get("confirmed", [])]
    inline = [n for n, raw in rows.items() if isinstance(row := decoded(raw), dict) and "user choice" in row]
    assert set(inline) <= set(visible)
    chronology = [n for n in rows if n in visible or n in refs.get("superseded", [])]
    inversions = sum(x > y for i, x in enumerate(chronology) for y in chronology[i + 1:])
    canonical = json.dumps(payload, sort_keys=True).encode()
    return dict(bytes=study.size(view), estimated=(study.size(view) + 2) // 3,
                rows=len(rows), visible_choices=len(visible), inline_choices=len(inline),
                inversions=inversions, recovered_sha=hashlib.sha256(canonical).hexdigest(),
                view_sha=study.digest(view), changed=int(baseline is not None and baseline != view))


def samples(repeat):
    for case in cases():
        def render():
            return bridge.render(case.packet, initial=True, limit=case.limit, launcher=study.LAUNCHER,
                                 record_offset=case.offset)

        view = render()
        measures = []
        for _ in range(repeat):
            start = time.perf_counter_ns()
            other = render()
            measures.append((time.perf_counter_ns() - start) / 1e6)
            assert view == other
        yield "development", case.name, view, measures
    for family, seed, variant in (("primary", "rcc-series-2412", False), ("variation", "rcc-holdout-2412", True)):
        for name, facts in keys(seed).items():
            events = history(name, facts, variant)
            view = study.backward(facts, events)[0]
            yield family, name, view, []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layouts", action="store_true", help="Compare experimental views of the beta.2 return.")
    parser.add_argument("--repeat", type=int, choices=(1, 5, 15, 31), default=5)
    options = parser.parse_args()
    if not __debug__ or os.environ.get("CLAUDEXX_ISOLATED_TEST") != "1":
        parser.error("Use an isolated test directory with assertions enabled.")
    if options.layouts:
        assert (Path(bridge.__file__).parent / "VERSION").read_text().strip() == "1.1.0-beta.2"
    for family, name, original, measures in samples(options.repeat):
        for strategy in ("ABCDE" if options.layouts else "-"):
            view = layout(original, strategy) if options.layouts else original
            row = metrics(view, original if options.layouts else None)
            if measures and not options.layouts:
                row.update(median_ms=statistics.median(measures), min_ms=min(measures), max_ms=max(measures))
            print(json.dumps(dict(family=family, case=name, layout=strategy, **row), sort_keys=True))


if __name__ == "__main__":
    main()
