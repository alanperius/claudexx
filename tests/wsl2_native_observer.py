"""Classify failures in the pinned paired-agent fixture without logging its data."""

from contextlib import suppress
import json
import re
from unittest.mock import patch

import native_agent_pair as fixture


MODEL_SCREENS = ("marker recovery", "ordinary follow-up", "independent Claude decision")
INPUT_SCREENS = ("ready composer", "visible draft")
BLOCKERS = ("quick safety check", "do you want to use this api key?", "esc to interrupt")
QUESTION = re.compile(r"Native Claude fixture question (\d+)\. What changed\?")


def composer_state(view, expected):
    rows = [match[1].rstrip() for line in view.splitlines()
            if (match := re.fullmatch(r"[ \t]*❯[ \t]*(.*)", line))]
    latest = rows[-1] if rows else None
    has_blocker = any(blocker in view.lower() for blocker in BLOCKERS)
    return latest == "", bool(expected and latest == expected), has_blocker


def classify_provider(captured, start, prompt):
    matching = [payload for payload in captured[start:] if prompt and prompt in json.dumps(payload)]
    question = QUESTION.fullmatch(prompt)
    expected = re.compile(rf"Codex-cycle-{question[1]}-[a-f0-9]{{24}}") if question else None
    evidence = expected is not None and any(expected.search(block) for payload in matching
                                            for block in fixture.text_blocks(payload))
    return len(matching), evidence


def receipt_indicators(before, current):
    pending = (before.get("return_pending") or {}).get("receipt")
    current_pending = (current.get("return_pending") or {}).get("receipt")
    before_attempt = before.get("return_attempt") or {}
    attempt = current.get("return_attempt") or {}
    return {
        "was_armed": bool(pending and before.get("next_prompt_receipt") == pending),
        "same_pending": bool(pending and current_pending == pending),
        "attempt_changed": before_attempt != attempt,
        "attempt_matches_pending": bool(pending and attempt.get("receipt") == pending),
        "checkpoint_changed": before.get("return_checkpoint") != current.get("return_checkpoint"),
    }


def packet_indicators(path, receipt, prior, expected):
    reused = bool(receipt and receipt == prior)
    contains_marker = False
    if expected and isinstance(receipt, str) and re.fullmatch(r"[a-f0-9-]{36}", receipt):
        packet = json.loads((path.parent / f"{receipt}.return.json").read_bytes())
        contains_marker = expected in json.dumps(packet.get("records", ()))
    return {"same_receipt_as_previous_round": reused, "marker_in_active_packet": contains_marker}


class ObservedClaude(fixture.ClaudeTerminal):
    def submit(self, text):
        self.observed_prompt = text
        self.observed_offset = len(getattr(self, "provider_requests", ()))
        self.before_turn = {}
        self.packet_facts = {}
        if hasattr(self, "bridge_binding"):
            with suppress(OSError, ValueError):
                self.before_turn = json.loads(self.bridge_binding.read_bytes())
        if question := QUESTION.fullmatch(text):
            with suppress(OSError, ValueError, AttributeError):
                updates = self.codex_requests[-1:]
                marker = re.search(rf"Codex-cycle-{question[1]}-[a-f0-9]{{24}}", json.dumps(updates))
                receipt = (self.before_turn.get("return_pending") or {}).get("receipt")
                prior = getattr(self, "previous_round_receipt", None)
                self.previous_round_receipt = receipt
                self.packet_facts = {"round": int(question[1])} | packet_indicators(
                    self.bridge_binding, receipt, prior, marker[0] if marker else None)
        return super().submit(text)

    def wait_screen(self, predicate, label, timeout=18, stable=0):
        try:
            return super().wait_screen(predicate, label, timeout=30 if label in MODEL_SCREENS else timeout,
                                       stable=stable)
        except AssertionError:
            if label in (*MODEL_SCREENS, *INPUT_SCREENS):
                with suppress(Exception):
                    view = "\n".join(self.screen.display)
                    prompt = getattr(self, "observed_prompt", "")
                    empty, draft, blocker = composer_state(view, prompt)
                    matching, evidence = classify_provider(getattr(self, "provider_requests", ()),
                                                           getattr(self, "observed_offset", 0), prompt)
                    print(f"Claude fixture timeout at {label}: empty_composer={empty}, matching_draft={draft}, "
                          f"blocked={blocker}, matching_requests={matching}, return_marker_in_evidence={evidence}",
                          flush=True)
                    if label == "marker recovery":
                        state = json.loads(self.bridge_binding.read_bytes())
                        facts = self.packet_facts | receipt_indicators(self.before_turn, state)
                        print("WSL2 return state on timeout: " + json.dumps(facts), flush=True)
            raise


def main():
    original = fixture.exercise_rounds

    def exercise(claude, codex, anthropic, openai, binding, *args):
        claude.provider_requests = anthropic.captured
        claude.codex_requests = openai.received
        claude.bridge_binding = binding
        return original(claude, codex, anthropic, openai, binding, *args)

    with patch.object(fixture, "ClaudeTerminal", ObservedClaude), patch.object(fixture, "exercise_rounds", exercise):
        fixture.main()


if __name__ == "__main__":
    main()
