"""Verify benchmark captures before disclosing synthetic JSON lines."""

import argparse
import json
from pathlib import Path
import re
import statistics

CASES = (("initial", 100_000), ("incremental", 8_000))
CORPORA = ("repeat", "mixed", "unique")
VARIANTS = ("baseline", "candidate")
TIMINGS = ("elapsed_ns", "peak_rss_bytes")
METRICS = {"context_duplicate_text", "context_truncated", "context_records_eligible", "context_candidates",
           "context_input_budget_bytes", "context_input_used_bytes"}
SEMANTICS = {"output_digest", "ordered_ids_digest", "rows_selected", "body_bytes", "charged_bytes",
             "body_selects", "metrics"}
RECORD = {"archive_digest", "archive_bytes", "archive_rows", "source_bytes", "nominal_bytes",
          "corpus", "case", "budget", "after", "orders", "semantic_parity", "semantics", "samples", "summary"}
FAILURES = {"AssertionError", "ValueError", "RuntimeError", "OSError", "PermissionError", "FileNotFoundError",
            "FileExistsError", "CalledProcessError", "TimeoutExpired", "insufficient-disk"}


def unique_object(items):
    result = dict(items)
    assert len(result) == len(items)
    return result


def numeric(values, *, floor=0):
    return all(type(value) is int and value >= floor for value in values)


def valid_digest(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value)


def verify_result(record, corpus, case, budget, nominal, order):
    assert set(record) == RECORD
    assert (record["corpus"], record["case"], record["budget"]) == (corpus, case, budget)
    assert record["nominal_bytes"] == nominal and record["orders"] == order
    assert numeric((record["budget"], record["nominal_bytes"], record["after"], record["source_bytes"],
                    record["archive_bytes"], record["archive_rows"]))
    assert nominal <= record["source_bytes"] < nominal + 3_000_000
    assert record["semantic_parity"] is True
    assert valid_digest(record["archive_digest"])
    assert 0 < record["archive_bytes"] <= 3 * 1024**3 and record["archive_rows"] > 0
    assert record["after"] == (0 if case == "initial" else max(0, record["archive_rows"] - 250))
    semantics = record["semantics"]
    assert set(semantics) == SEMANTICS
    assert all(valid_digest(semantics[key]) for key in ("output_digest", "ordered_ids_digest"))
    assert numeric(semantics[key] for key in ("rows_selected", "body_bytes", "charged_bytes", "body_selects"))
    assert isinstance(semantics["metrics"], dict) and semantics["metrics"].keys() <= METRICS
    assert numeric(semantics["metrics"].values())
    assert 0 < semantics["rows_selected"] <= record["archive_rows"] and 0 < semantics["charged_bytes"] <= budget
    assert set(record["samples"]) == set(record["summary"]) == set(VARIANTS)
    for variant in VARIANTS:
        sample = record["samples"][variant]
        assert isinstance(sample, list) and len(sample) == len(order)
        for item in sample:
            assert {key: value for key, value in item.items() if key not in TIMINGS} == semantics
            assert set(item) == SEMANTICS | set(TIMINGS)
            assert numeric(item[field] for field in SEMANTICS - {"metrics", "output_digest", "ordered_ids_digest"})
            assert numeric(item["metrics"].values())
        summary = record["summary"][variant]
        assert set(summary) == set(TIMINGS)
        for field in TIMINGS:
            values = [item[field] for item in sample]
            assert numeric(values, floor=1)
            assert set(summary[field]) == {"median", "min", "max"}
            assert all(type(value) in (float, int) for value in summary[field].values())
            assert summary[field] == {"median": statistics.median(values), "min": min(values), "max": max(values)}


def inspect(path, stage):
    """Return each complete and verified corpus pair, plus fixed status objects."""
    messages = [json.loads(line, object_pairs_hook=unique_object) for line in path.read_text().splitlines() if line.strip()]
    assert 0 < len(messages) <= 9 and all(isinstance(item, dict) for item in messages)
    fields, *remaining = messages
    assert set(fields) == {"preflight", "stage", "package_members_each", "free_bytes", "required_free_bytes"}
    assert (fields["preflight"], fields["stage"], fields["package_members_each"]) == ("ntfs-amd64-hosted", stage, 32)
    assert fields["required_free_bytes"] == (2 if stage == "smoke" else 8) * 1024**3
    assert numeric((fields["package_members_each"], fields["free_bytes"], fields["required_free_bytes"]))
    footer = None
    if remaining and "exit" in remaining[-1]:
        footer = remaining.pop()
        assert set(footer) == {"exit", "stderr_empty", "timeout"}
        assert numeric((footer["exit"],)) and type(footer["stderr_empty"]) is type(footer["timeout"]) is bool
    final = None
    if remaining and "complete" in remaining[-1]:
        final = remaining.pop()
        assert final == {"complete": stage, "scratch_empty": True, "children_reaped": True}
    failure = None
    if remaining and "failure" in remaining[-1]:
        failure = remaining.pop()
        assert final is None and set(failure) == {"failure", "errno"} and failure["failure"] in FAILURES
        assert failure["errno"] is None or type(failure["errno"]) is int
    nominal, pairs = (1_000_000, 1) if stage == "smoke" else (1_000_000_000, 4)
    order = [list(VARIANTS if index % 2 == 0 else VARIANTS[::-1]) for index in range(pairs)]
    assert len(remaining) <= 6
    validated = []
    for index, record in enumerate(remaining):
        corpus = CORPORA[index // 2]
        case, budget = CASES[index % 2]
        verify_result(record, corpus, case, budget, nominal, order)
        if index % 2 == 1:
            first = remaining[index - 1]
            for field in ("archive_digest", "archive_bytes", "archive_rows", "source_bytes"):
                assert first[field] == record[field]
            validated.extend((first, record))
    assert final is None or len(validated) == 6
    safe = [fields, *validated, *(entry for entry in (failure, final, footer) if entry is not None)]
    return validated, safe


def verify(path, stage):
    records, messages = inspect(path, stage)
    assert len(messages) == 9 and len(records) == 6
    assert messages[0]["free_bytes"] >= messages[0]["required_free_bytes"]
    assert messages[-2] == {"complete": stage, "scratch_empty": True, "children_reaped": True}
    assert messages[-1] == {"exit": 0, "stderr_empty": True, "timeout": False}
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("smoke", "large"))
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    for record in verify(args.capture, args.stage):
        start, end = [record["summary"][variant]["elapsed_ns"]["median"] for variant in VARIANTS]
        windows_peak = [record["summary"][variant]["peak_rss_bytes"]["median"] for variant in VARIANTS]
        print(f"{record['corpus']:>6} {record['case']:>11} {start/1e6:9.3f} → {end/1e6:9.3f} ms  "
              f"{(end/start-1)*100:6.1f}%  Δ peak {(windows_peak[1]-windows_peak[0])/1024**2:+.2f} MiB")


if __name__ == "__main__":
    main()
