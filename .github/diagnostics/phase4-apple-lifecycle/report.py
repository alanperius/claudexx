"""Only publish recorded milestones. Do not copy model, CLI or PTY text into CI."""
import json
from pathlib import Path
import sys

IDENTITY = "Verified foreground listener identity."
CACHES = "Both native CLI caches match the pinned 32-member candidate package."
STOP = ["Owned foreground child reaped.", "Owned foreground process reaped and socket pool checked."]
RETRY = ["Paired fixture App Server socket path fits Darwin.", CACHES, IDENTITY, CACHES,
         "One foreground Codex request verified.", *STOP, "Foreground retry complete."]
ROLLBACK = [
    IDENTITY, "active-1", "active-2", "phase4-upgrade-preserved", "first-two-requests",
    "Guidance v3 and v4 verified in both requests.", "incremental-turn-complete",
    "foreground-terminal-complete", "active-3", "beta6-ack-and-push", "active-4",
    "same-thread-and-rollout-reinstalled", "first-four-foreground-requests", "reopened-ready",
    "reopened-foreground-turn", "reopened-shortcut", "reopened-new-record-only",
    "reopened-ack-and-no-replay", *STOP, "Foreground rollback complete.",
]
FAULTS = ("setup existing-link existing-variable config launch poll timeout resolve target pool inventory "
          "socket lock recheck connect peer-uid peer-pid scenario no-child reap residual-pool residual-lock "
          "residual-verify residual-socket residual-unlock pool-final").split()
FAILURES = {f"Diagnostic {kind} {stage}" for kind in ("failure", "cleanup") for stage in FAULTS}
EXPECTED = {
    "original_terminal_reaped": True, "same_uuid_reopened": True, "preserved_pending": True,
    "same_receipt_retried": True, "unchanged_checkpoint_until_ack": True, "explicit_ack": True,
    "ordinary_hook_context_attachments": 0, "marker_per_retry_hook_output": 1,
    "push_and_retry_provider_calls": 0, "marker_per_fault_payload": 1, "correlated_stopfailure": True,
}


def unique(items):
    result = dict(items)
    assert len(result) == len(items)
    return result


def verify(case, rc, data):
    expected = {"retry": RETRY, "rollback": ROLLBACK}[case]
    assert len(data) <= 65536
    stages, records = [], []
    for line in data.decode("utf-8").splitlines():
        if line.startswith("Diagnostic "):
            if line in FAILURES:
                print(line, flush=True)
            raise AssertionError("diagnostic failed")
        if line.startswith("{"):
            records.append(json.loads(line, object_pairs_hook=unique))
        else:
            assert line in expected
            stages.append(line)
            print(line, flush=True)
    assert rc == "0" and stages == expected
    if case == "rollback":
        assert not records
        return
    report, = [r for r in records if "case" in r]
    assert report["case"] == "foreground-local-429"
    for key, value in EXPECTED.items():
        assert type(report[key]) is type(value) and report[key] == value
    assert type(report["fault_payloads"]) is int and report["fault_payloads"] > 0
    assert not any(key.endswith("_failed") or key.endswith("_diagnostic") for r in records for key in r)
    hooks = [r["hook_observation"] for r in records if "hook_observation" in r]
    assert [h["phase"] for h in hooks] == ["fault", "ordinary-after-rate-limit", "retry", "ordinary-after-ack"]
    for event, included in zip(hooks, [True, False, True, False], strict=True):
        assert event["context"] is included and event["marker_count"] == int(included)
        assert event["evidence_header"] is included and not event["system_evidence_header"]
        assert event["status"] == event["system_marker_count"] == 0
    print("Confirmed local 429, StopFailure, same receipt, retry, ACK and no further attachment.")


if __name__ == "__main__":
    with Path(sys.argv[3]).open("rb") as stream:
        verify(sys.argv[1], sys.argv[2], stream.read(65537))
