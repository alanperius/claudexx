"""Private beta.6 recovery observer for a local Claude provider rejection."""

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch
from uuid import uuid4

import native_agent_pair as pair
from codexp_cli import bridge


FAULT = "Please answer the fictional rate limit fixture."
FIRST = "Independent follow up 1."
RETRY = "Native Claude fixture question 1. Read the retried update."
AFTER_ACK = "Independent follow up 2."
AFTER_ACK_REPLY = "Mock reply for the acknowledged receipt."
PHASES = {FIRST: "ordinary-after-rate-limit", RETRY: "retry", AFTER_ACK: "ordinary-after-ack"}

original_post = pair.ClaudeProvider.do_POST
original_open = pair.ClaudeTerminal.__init__
rejections = []
posts = []
wire = []
replied = []


def current_input(payload, prompt):
    # The observed Claude request can append one system message to the user's text.
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages:
        return False
    message = messages[-1]
    if isinstance(message, dict) and message.get("role") == "system":
        message = messages[-2] if len(messages) >= 2 else None
    if not isinstance(message, dict) or message.get("role") != "user":
        return False
    parts = message.get("content")
    if isinstance(parts, str):
        return prompt == AFTER_ACK and parts == prompt
    if not isinstance(parts, list) or not parts or not isinstance(parts[-1], dict):
        return False
    last = parts[-1]
    return last.get("type") == "text" and last.get("text") == prompt


def fault_in_user_suffix(payload):
    for message in reversed(payload.get("messages", [])):
        if message.get("role") != "user":
            return False
        content = message.get("content", [])
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        if any(isinstance(part, dict) and part.get("type") == "text"
               and isinstance(part.get("text"), str) and FAULT in part["text"] for part in content):
            return True
    return False


def provider_post(handler):
    if not handler.path.startswith("/v1/messages") or "count_tokens" in handler.path:
        return original_post(handler)
    raw = handler.rfile.read(int(handler.headers["Content-Length"]))
    data = json.loads(raw)
    target = current_input(data, FAULT)
    posts.append((target, FAULT in json.dumps(data.get("messages", [])), fault_in_user_suffix(data)))
    if not target:
        reader = handler.rfile
        original_send_data = handler.send_data
        phase = next((name for prompt, name in PHASES.items() if current_input(data, prompt)), None)

        def observe_send_data(payload, content_type="application/json"):
            expected = b"Mock reply."
            if phase == PHASES[AFTER_ACK]:
                assert payload.count(expected) == 1
                payload = payload.replace(expected, AFTER_ACK_REPLY.encode(), 1)
                expected = AFTER_ACK_REPLY.encode()
            original_send_data(payload, content_type)
            if phase is not None:
                replied.append((phase, expected in payload, b"Codex-cycle-1-" in payload))

        try:
            handler.rfile = io.BytesIO(raw)
            with patch.object(handler, "send_data", observe_send_data):
                return original_post(handler)
        finally:
            handler.rfile = reader
    error = json.dumps({
        "type": "error",
        "error": {"type": "rate_limit_error", "message": "Synthetic provider rate limit."},
    }).encode()
    handler.send_response(429)
    handler.send_header("Retry-After", "0")
    handler.send_header("x-should-retry", "false")
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(error)))
    handler.end_headers()
    wire.append("headers")
    handler.wfile.write(error)
    handler.wfile.flush()
    wire.append("flushed")
    handler.server.captured.append(data)
    rejections.append((429, data))


def capture_open(terminal, binary, transcript, cwd, env):
    original_open(terminal, binary, transcript, cwd, env)
    terminal.fixture_environment = binary, cwd, env


def close_once(terminal, *prior):
    if getattr(terminal, "fixture_closed", False):
        return False
    terminal.fixture_closed = True
    return pair.Terminal.__exit__(terminal, *prior)


def state_at(binding, sid, thread):
    state = json.loads(binding.read_bytes())
    assert state["uuid"] == sid and state["thread_id"] == thread
    return state


def marker_count(payload, marker):
    return sum(block.count(marker) for block in pair.text_blocks(payload))


def payload_positions(request, marker, rejected_blocks):
    prompts = {FAULT: "fault", FIRST: "ordinary"}
    roles = {"user", "assistant", "system", "tool", "developer"}
    positions = []
    messages = request.get("messages", [])
    for offset, message in enumerate(reversed(messages)):
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if not isinstance(role, str) or role not in roles:
            role = "other"
        pieces = message.get("content")
        if isinstance(pieces, str):
            pieces = [{"type": "text", "text": pieces}]
        if not isinstance(pieces, list):
            continue
        for index, piece in enumerate(pieces):
            if not isinstance(piece, dict) or piece.get("type") != "text":
                continue
            line = piece.get("text")
            if not isinstance(line, str):
                continue
            draft, occurrences = prompts.get(line), line.count(marker)
            if draft or occurrences:
                following = pieces[index + 1] if index + 1 < len(pieces) else None
                next_text = following.get("text") if isinstance(following, dict) and following.get("type") == "text" else None
                adjacent_draft = prompts.get(next_text) if role == "user" and isinstance(next_text, str) else None
                positions.append({"offset": offset, "role": role, "part": index, "parts": len(pieces),
                                  "draft": draft, "adjacent_draft": adjacent_draft, "markers": occurrences,
                                  "evidence_header": "[codexp:codex-evidence:v2]" in line,
                                  "same_block_as_rejection": bool(occurrences and line in rejected_blocks)})
    return {"matches": len(positions), "last_matches": positions[:16]}


def terminal_view(terminal):
    return "\n".join(line.rstrip() for line in terminal.screen.display)


def turn_active(view):
    return "esc to interrupt" in view.casefold()


def provider_counts():
    return len(posts), len(rejections), len(wire)


def wait_for_fault_settle(terminal, *, timeout=105, stable=2.5):
    deadline = time.monotonic() + timeout
    since = None
    prior = None
    while time.monotonic() < deadline:
        terminal.drain()
        now = time.monotonic()
        screen = terminal_view(terminal)
        sample = provider_counts()
        idle = terminal.ready(screen) and not turn_active(screen)
        if not idle or sample != prior:
            since = now if idle else None
        elif since is None:
            since = now
        elif now - since >= stable and provider_counts() == sample:
            return sample
        prior = sample
    raise AssertionError("The rate-limited Claude fixture did not settle.")


def draft_layout(payload, prompt):
    roles = {"user", "assistant", "system", "tool", "developer"}
    types = {"text", "thinking", "redacted_thinking", "tool_use", "tool_result", "image"}
    messages = payload.get("messages", [])
    if not isinstance(messages, list):
        return {"messages": "invalid", "matches": []}

    def safe_label(value, allowed):
        return value if isinstance(value, str) and value in allowed else "other"

    hits = []
    for offset, message in enumerate(reversed(messages)):
        if not isinstance(message, dict):
            continue
        role = safe_label(message.get("role"), roles)
        parts = message.get("content")
        if isinstance(parts, str):
            shape = "string"
            parts = [{"type": "text", "text": parts}]
        elif isinstance(parts, list):
            shape = "list"
        else:
            continue
        for index, part in enumerate(parts):
            if not isinstance(part, dict):
                continue
            text = part.get("text")
            if not isinstance(text, str) or prompt not in text:
                continue
            hits.append({"offset": offset, "role": role, "shape": shape, "part": index,
                         "part_count": len(parts), "kind": safe_label(part.get("type"), types),
                         "exact": text == prompt, "whole_line": prompt in text.splitlines(),
                         "evidence_header": "[codexp:codex-evidence:v2]" in text})
    return {"tail_roles": [safe_label(item.get("role"), roles) if isinstance(item, dict) else "other"
                           for item in messages[-12:]], "matches": hits[:12], "match_count": len(hits)}


def terminal_interaction(terminal, provider, prompt, reply, *, settle_counts=None):
    phase = PHASES[prompt]
    start, post_start, send_start = len(provider.captured), len(posts), len(replied)
    sent = []
    original_send = terminal.send

    def observe_send(data):
        if settle_counts is not None and data in (prompt.encode(), b"\r"):
            assert not turn_active(terminal_view(terminal)) and provider_counts() == settle_counts, (
                "The rate-limit fixture became active again before the follow-up."
            )
        original_send(data)
        if data == prompt.encode():
            sent.append("draft")
        if data == b"\r":
            sent.append("enter")

    def snapshot():
        recent = provider.captured[start:]
        matched = [item for item in recent if current_input(item, prompt)]
        responses = [item for item in replied[send_start:] if item[0] == phase]
        screen = "\n".join(line.rstrip() for line in terminal.screen.display)
        return {"interaction": phase, "draft_sent": sent.count("draft"), "enter_sent": sent.count("enter"),
                "eligible_posts": len(posts) - post_start, "attributed_posts": len(matched),
                "eligible_posts_classified_fault": sum(is_fault for is_fault, _, _ in posts[post_start:]),
                "prompt_seen_anywhere": sum(prompt in json.dumps(item.get("messages", [])) for item in recent),
                "response_write_returned": len(responses),
                "response_has_expected_fixture_text": sum(item[2] if phase == "retry" else item[1] for item in responses),
                "reply_visible": reply in screen, "composer_ready": terminal.ready(screen),
                "input_visible": prompt in screen, "interrupt_hint": "esc to interrupt" in screen.lower(),
                "rate_limit_hint": "rate limit" in screen.lower(), "api_error_hint": "api error" in screen.lower()}

    try:
        with patch.object(terminal, "send", observe_send):
            terminal.submit(prompt)
        terminal.wait_screen(lambda view: reply in view and terminal.ready(view), "matching local reply", stable=0.4)
        matched = [item for item in provider.captured[start:] if current_input(item, prompt)]
        assert matched
    except AssertionError:
        try:
            report = snapshot() | {"passed": False}
            if phase == "ordinary-after-ack":
                report["draft_layouts"] = [draft_layout(payload, prompt) for payload in provider.captured[start:start + 3]]
            print(json.dumps(report, sort_keys=True), flush=True)
        except (AttributeError, OSError, TypeError, ValueError):
            pass
        raise
    print(json.dumps(snapshot() | {"passed": True}, sort_keys=True), flush=True)
    return matched


def assert_preserved(state, receipt, attempt):
    assert state["return_pending"]["receipt"] == receipt and state["return_attempt"] == attempt
    assert "return_checkpoint" not in state


def wait_for_armed_receipt(binding, previous, thread, drain, timeout=16):
    """Keep old terminal output from standing in for a newly armed transfer."""
    deadline = time.monotonic() + timeout
    while True:
        state = json.loads(binding.read_bytes())
        if state.get("thread_id") != thread:
            raise AssertionError("The paired fixture binding moved to a different Codex thread.")
        receipt = (state.get("return_pending") or {}).get("receipt")
        if receipt and receipt != previous and receipt == state.get("next_prompt_receipt") == state.get("resume_receipt"):
            return receipt
        if time.monotonic() >= deadline:
            raise AssertionError("The current transfer did not publish a fresh receipt with both selectors.")
        drain()

def require_observed_hook(trace, phase, *, context, marker_count, expected_notice=False):
    matching = []
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        matching = [item for path in trace.glob("observation-*.json")
                    if (item := json.loads(path.read_bytes()))["phase"] == phase]
        if matching:
            break
        time.sleep(0.02)
    if len(matching) != 1:
        routes = [json.loads(path.read_bytes()) for path in trace.glob("route-*.json")]
        from collections import Counter

        stages = Counter(item["stage"] for item in routes)
        guards = Counter(item["guard"] for item in routes)
        forwarded = Counter((item.get("event"), item.get("draft"), item.get("session_matches"),
                             item.get("status"), item.get("observed"), item.get("stdin"), item.get("stdout"))
                            for item in routes if item["stage"] == "forwarded")
        print(json.dumps({"route_diagnostic": phase, "matching": len(matching), "stages": stages, "guards": guards,
                          "forwarded": [{"case": case, "count": count} for case, count in forwarded.items()]},
                         sort_keys=True), flush=True)
        raise AssertionError("The fixture hook observation is missing or ambiguous.")
    result = matching[0]
    assert result["status"] == 0 and result["stdout"] in {"empty", "json"}
    assert result["context"] == context and result["marker_count"] == marker_count
    assert result["evidence_header"] == context
    assert result["system_marker_count"] == 0 and not result["system_evidence_header"]
    if expected_notice:
        assert result["system_message"]
    print(json.dumps({"hook_observation": result}, sort_keys=True), flush=True)


def verify(claude, codex, anthropic, openai, binding, board, sid, thread, rounds):
    marker = f"Codex-cycle-1-{uuid4().hex[:24]}"
    binary, cwd, env = claude.fixture_environment
    trace = cwd.parent / "hook-observation"
    assert trace.is_dir() and not trace.is_symlink()
    (trace / "witness.json").write_text(json.dumps({"session": sid, "marker": marker}))
    before_state = state_at(binding, sid, thread)
    assert not before_state.get("return_pending") and "return_checkpoint" not in before_state
    initial = len(openai.received), len(anthropic.captured)
    before = len(codex.output)
    codex.prompt(f"Synthetic update: {marker}")
    codex.wait(b"state=done:app=codex", after=before)
    assert len(openai.received) == initial[0] + 1 and len(anthropic.captured) == initial[1]
    assert marker in json.dumps(openai.received[-1])

    old_pid = claude.pid
    claude.__exit__(None, None, None)
    try:
        os.waitpid(old_pid, os.WNOHANG)
    except ChildProcessError:
        pass
    else:
        raise AssertionError("The original Claude fixture terminal was not reaped.")

    before = len(codex.output)
    codex.prompt("$to-claude")
    codex.wait(b"$claudexx:to-claude", after=before)
    codex.send(b"\r")
    resume = f"claude --resume {sid}".encode()
    codex.wait(resume, after=before)
    codex.wait(b"Claude already open?", after=before)
    assert board.read_bytes() == resume
    receipt = wait_for_armed_receipt(binding, None, thread, codex.drain)
    state = state_at(binding, sid, thread)
    assert state["return_pending"]["receipt"] == state["next_prompt_receipt"] == state["resume_receipt"] == receipt
    no_prepare_requests = len(openai.received), len(anthropic.captured)
    assert no_prepare_requests == (initial[0] + 1, initial[1])
    packet_before = bridge.archived_packet(binding.parent, sid, receipt)
    assert sum(record.get("text", "").count(marker) for record in packet_before["records"]) >= 1

    reopened = pair.ClaudeTerminal.__new__(pair.ClaudeTerminal)
    original_open(reopened, binary, sid, cwd, env)
    with reopened:
        assert reopened.pid != old_pid
        reopened.wait_screen(reopened.ready, "same synthetic Claude UUID")
        assert not rejections and not wire
        calls_start = len(posts)
        sent = []
        original_send = reopened.send

        def observe_send(data):
            original_send(data)
            if data == FAULT.encode():
                sent.append("draft")
            if data == b"\r":
                sent.append("enter")

        try:
            with patch.object(reopened, "send", observe_send):
                reopened.submit(FAULT)
            deadline = time.monotonic() + 16
            while not rejections and time.monotonic() < deadline:
                reopened.drain()
            assert rejections, "Local HTTP rate limit handler did not send the rejection."
            settled = wait_for_fault_settle(reopened)
        except AssertionError:
            observations = posts[calls_start:]
            try:
                current = state_at(binding, sid, thread)
            except (AssertionError, KeyError, OSError, TypeError, ValueError):
                current = None
            screen = "\n".join(reopened.screen.display)
            print(json.dumps({"rate_limit_phase_failed": True, "local_message_posts": len(observations),
                              "fault_text_in_messages": sum(seen for _, seen, _ in observations),
                              "fault_text_in_user_suffix": sum(seen for _, _, seen in observations),
                              "fault_classified": sum(selected for selected, _, _ in observations),
                              "sent_draft": sent.count("draft"), "sent_enter": sent.count("enter"),
                              "attempt_recorded": bool(current.get("return_attempt")) if current is not None else None,
                              "receipt_still_armed": current.get("next_prompt_receipt") == receipt if current is not None else None,
                              "composer_ready": reopened.ready(screen),
                              "dialog": any(title in screen.lower() for title in ("quick safety check", "do you want to use")),
                              "visible_api_error": "api error" in screen.lower(),
                              "headers_sent": wire.count("headers"), "body_flushed": wire.count("flushed")}, sort_keys=True),
                  flush=True)
            raise
        first_failures = tuple(rejections)
        require_observed_hook(trace, "fault", context=True, marker_count=1)
        assert sent == ["draft", "enter"] and len(first_failures) == wire.count("headers") == wire.count("flushed")
        assert all(code == 429 and marker_count(payload, marker) == 1 for code, payload in first_failures)
        state = state_at(binding, sid, thread)
        old_attempt = state["return_attempt"]
        assert old_attempt["receipt"] == receipt and old_attempt["prompt"]
        assert_preserved(state, receipt, old_attempt)
        failure = state.get("return_failure")
        assert failure is not None
        assert failure["receipt"] == receipt and failure["event"] == "StopFailure"
        assert failure["prompt"] == old_attempt["prompt"]

        print(json.dumps({"rate_limit_preserved": True, "fault_payloads": len(first_failures),
                          "marker_per_fault_payload": 1, "correlated_stopfailure": failure is not None,
                          "post_counts_before_followup": settled}), flush=True)
        ordinary = terminal_interaction(reopened, anthropic, FIRST, "Mock reply.", settle_counts=settled)
        before_asserts = state_at(binding, sid, thread)
        rejected_blocks = tuple(block for _, payload in first_failures
                                for block in pair.text_blocks(payload) if marker in block)
        print(json.dumps({"evidence_provenance": True,
                          "rejected_blocks": len(rejected_blocks),
                          "distinct_rejected_blocks": len(set(rejected_blocks)),
                          "fault_positions": [payload_positions(payload, marker, rejected_blocks)
                                              for _, payload in first_failures[:3]],
                          "ordinary_positions": [payload_positions(payload, marker, rejected_blocks)
                                                 for payload in ordinary[:3]],
                          "fault_payloads": len(first_failures), "ordinary_payloads": len(ordinary),
                          "receipt_retained": (before_asserts.get("return_pending") or {}).get("receipt") == receipt,
                          "attempt_unchanged": before_asserts.get("return_attempt") == old_attempt,
                          "checkpoint_absent": "return_checkpoint" not in before_asserts}, sort_keys=True), flush=True)
        require_observed_hook(trace, "ordinary-after-rate-limit", context=False, marker_count=0,
                              expected_notice=failure is not None)
        assert_preserved(before_asserts, receipt, old_attempt)
        assert tuple(rejections) == first_failures

        count_before_retry = len(anthropic.captured)
        reopened.submit("/to-claude --retry")
        reopened.wait_screen(lambda view: "Updates ready for your next message" in view and reopened.ready(view),
                             "explicit rate limit retry")
        armed = state_at(binding, sid, thread)
        assert armed["return_pending"]["receipt"] == armed["return_retry"] == armed["next_prompt_receipt"] == receipt
        assert "return_checkpoint" not in armed and len(anthropic.captured) == count_before_retry
        retry = terminal_interaction(reopened, anthropic, RETRY, marker)
        require_observed_hook(trace, "retry", context=True, marker_count=1)
        assert len(retry) == 1
        historical_count = max(marker_count(item, marker) for item in ordinary)
        retry_payload_count = marker_count(retry[0], marker)
        assert 1 <= retry_payload_count <= historical_count + 1
        pending = state_at(binding, sid, thread)
        retried_attempt = pending["return_attempt"]
        assert retried_attempt["receipt"] == receipt and retried_attempt["prompt"] != old_attempt["prompt"]
        assert_preserved(pending, receipt, retried_attempt)
        assert not pending.get("return_retry") and tuple(rejections) == first_failures
        assert bridge.archived_packet(binding.parent, sid, receipt) == packet_before

        active = Path(env["CLAUDE_CONFIG_DIR"]) / "plugins/cache/claudexx-marketplace/claudexx/0.3.0-beta.6"
        from mac_server import attest_installed_caches
        attest_installed_caches(cwd.parent, env)
        result = subprocess.run([active / "bin/codexp", "return-history", sid, receipt, "--ack"],
                                cwd=cwd, env=env, capture_output=True, timeout=15)
        assert result.returncode == 0 and not result.stderr
        confirmed = state_at(binding, sid, thread)
        checkpoint = confirmed["return_checkpoint"]
        assert checkpoint["last_receipt"] == receipt and not confirmed.get("return_pending")
        print(json.dumps({"manual_checkpoint_confirmed": True, "pending_cleared": True}), flush=True)
        assert AFTER_ACK_REPLY not in terminal_view(reopened)
        try:
            final = terminal_interaction(reopened, anthropic, AFTER_ACK, AFTER_ACK_REPLY)
        except AssertionError:
            try:
                require_observed_hook(trace, "ordinary-after-ack", context=False, marker_count=0)
                final_snapshot = state_at(binding, sid, thread)
                print(json.dumps({"after_ack_diagnostic": True, "checkpoint_unchanged": final_snapshot.get("return_checkpoint") == checkpoint,
                                  "pending_still_cleared": not final_snapshot.get("return_pending"),
                                  "attempt_unchanged": final_snapshot.get("return_attempt") == confirmed.get("return_attempt")}), flush=True)
            except (AssertionError, KeyError, OSError, TypeError, ValueError):
                print(json.dumps({"after_ack_diagnostic": False}), flush=True)
            raise
        assert len(final) == 1 and marker_count(final[0], marker) <= retry_payload_count
        assert [item[1] for item in replied if item[0] == PHASES[AFTER_ACK]] == [True]
        require_observed_hook(trace, "ordinary-after-ack", context=False, marker_count=0)
        latest = state_at(binding, sid, thread)
        assert latest["return_checkpoint"] == checkpoint and not latest.get("return_pending")
        assert latest.get("return_attempt") == confirmed.get("return_attempt")
    try:
        os.waitpid(reopened.pid, os.WNOHANG)
    except ChildProcessError:
        pass
    else:
        raise AssertionError("reopened Claude child not reaped")
    observed_phases = [json.loads(path.read_bytes())["phase"] for path in trace.glob("observation-*.json")]
    assert sorted(observed_phases) == sorted(["fault", "ordinary-after-rate-limit", "retry", "ordinary-after-ack"])
    assert len(openai.received) == no_prepare_requests[0] and tuple(rejections) == first_failures
    print(json.dumps({"case": "foreground-local-429", "original_terminal_reaped": True,
                      "same_uuid_reopened": True, "fault_payloads": len(first_failures),
                      "marker_per_fault_payload": 1, "push_and_retry_provider_calls": 0,
                      "correlated_stopfailure": failure is not None, "preserved_pending": True,
                      "same_receipt_retried": True, "marker_per_retry_hook_output": 1,
                      "markers_in_retry_provider_payload": retry_payload_count,
                      "unchanged_checkpoint_until_ack": True, "explicit_ack": True,
                      "ordinary_hook_context_attachments": 0}, sort_keys=True), flush=True)


from mac_server import run_pair

with (patch.object(pair.ClaudeProvider, "do_POST", provider_post),
      patch.object(pair.ClaudeTerminal, "__init__", capture_open),
      patch.object(pair.ClaudeTerminal, "__exit__", close_once),
      patch.object(pair, "exercise_rounds", verify)):
    run_pair()
