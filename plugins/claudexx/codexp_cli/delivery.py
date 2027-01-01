"""Write-ahead state for delivery and recovery without another injection."""

from datetime import datetime, timezone

from . import history


def make_plan(report, thread_id, fingerprints, instructions_version, refresh_scope, payload_digest):
    return {
        "format": 1,
        "revision": report["sha256"],
        "thread": thread_id,
        "payload": payload_digest,
        "markers": {str(seq): fingerprint for seq, fingerprint in fingerprints.items()},
        "last_seq": report["preserved"],
        "archive_classification": report["classification"],
        "source_snapshot": {"bytes": report.get("source_bytes"), "file_id": report.get("source_identity")},
        "instructions_version": instructions_version,
        "refresh_scope": refresh_scope,
    }


def validate(plan, thread, db):
    if not isinstance(plan, dict) or plan.get("format") != 1 or plan.get("thread") != thread:
        raise history.TransferError("This pending delivery predates recovery metadata or belongs to another thread.")
    markers = {int(seq): digest for seq, digest in plan["markers"].items()}
    for seq, digest in plan.get("quote_anchors", {}).items():
        if int(seq) in markers or seq not in plan.get("peer_evidence", {}):
            raise history.TransferError("A pending quote does not have an independent origin.")
        markers[int(seq)] = digest
    report = history.metadata(db)
    if report["sha256"] != plan["revision"] or history.markers(db, markers) != markers:
        raise history.TransferError("The archive changed since the pending delivery. Its receipt remains intact.")
    for seq, stamps in plan.get("peer_evidence", {}).items():
        row = db.execute("SELECT * FROM records WHERE seq=?", (int(seq),)).fetchone()
        if not row or row["lane"] == "other" or not set(stamps) <= dict(history.peer_evidence(row)).keys():
            raise history.TransferError("A pending peer report could not be verified.")


def excerpt_ids(plan):
    """Count a quote-only excerpt once, excluding deferred supplements."""
    rows = set(plan["markers"]).union(plan.get("quote_anchors", {}))
    rows.update(seq for seq, stamps in plan.get("peer_evidence", {}).items() if stamps)
    return sorted(map(int, rows))


def apply(state, plan, *, uncertain=False):
    markers = plan["markers"]
    # Keep lineage for a quote-only delivery, including an uncertain one.
    # Its administrative host was never shown to the destination.
    if plan.get("quote_anchors"):
        state.setdefault("quote_anchors", {}).update(plan["quote_anchors"])
    if plan.get("peer_evidence"):
        receipts = state.setdefault("uncertain_peer_evidence" if uncertain else "peer_evidence", {})
        for seq, stamps in plan["peer_evidence"].items():
            receipts[seq] = sorted(set(receipts.get(seq, ())).union(stamps))
    if "admin_context" in plan:
        state["admin_context"] = plan["admin_context"]
    if uncertain:
        state.pop("open_prompt", None)
        state.pop("open_command", None)
        if plan["instructions_version"] is not None:
            state["uncertain_instructions_version"] = plan["instructions_version"]
        held = state.setdefault("uncertain_markers", {})
        held.update(markers)
        state.setdefault("unverified_deliveries", []).append({
            "payload": plan["payload"], "revision": plan["revision"],
            "records": excerpt_ids(plan),
            "instructions_version": plan["instructions_version"],
        })
    else:
        if "open_prompt" in plan:
            state["open_prompt"] = plan["open_prompt"]
        if "open_command" in plan:
            state["open_command"] = plan["open_command"]
        if plan["instructions_version"] is not None:
            state["instructions_version"] = plan["instructions_version"]
            state.pop("uncertain_instructions_version", None)
        if "task_state_v1" in plan:
            state["task_state_v1"] = plan["task_state_v1"]
        if "workspace_v1" in plan:
            state["workspace_v1"] = plan["workspace_v1"]
            state.pop("codex_paths_v1", None)
        state.setdefault("delivered", {}).update(markers)
        state["injected"] = sorted(set(state.get("injected", [])) | {int(seq) for seq in markers})
        if plan["payload"]:
            note_sync(state, "claude-to-codex")
    for key in ("revision", "last_seq", "archive_classification", "source_snapshot",
                "refresh_scope"):
        if plan[key] is not None:
            state[key] = plan[key]
    state.pop("pending_injection", None)


def sync_label(state):
    """Display only a canonical timestamp and known direction from the verified link."""
    sync = state.get("last_sync")
    if not isinstance(sync, dict):
        return "Unknown"
    direction, at = sync.get("direction"), sync.get("at")
    if direction not in ("claude-to-codex", "codex-to-claude") or not isinstance(at, str) or len(at) != 25:
        return "Unknown"
    try:
        stamp = datetime.fromisoformat(at)
    except ValueError:
        return "Unknown"
    if stamp.tzinfo != timezone.utc or stamp.isoformat(timespec="seconds") != at:
        return "Unknown"
    route = "Claude → Codex" if direction == "claude-to-codex" else "Codex → Claude"
    return f"{route}, {stamp:%Y-%m-%d %H:%M:%S} UTC"


def note_sync(state, direction):
    state["last_sync"] = {"direction": direction, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
