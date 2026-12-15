"""Classify failures in the pinned paired-agent fixture without logging its data."""

from contextlib import suppress
import json
import re
from unittest.mock import patch

import native_agent_pair as fixture


MODEL_SCREENS = ("marker recovery", "ordinary follow-up", "independent Claude decision")
INPUT_SCREENS = ("ready composer", "visible draft")
BLOCKERS = ("quick safety check", "do you want to use this api key?", "esc to interrupt")


def composer_state(view, expected):
    rows = [match[1].rstrip() for line in view.splitlines()
            if (match := re.fullmatch(r"[ \t]*❯[ \t]*(.*)", line))]
    latest = rows[-1] if rows else None
    has_blocker = any(blocker in view.lower() for blocker in BLOCKERS)
    return latest == "", bool(expected and latest == expected), has_blocker


def classify_provider(captured, start, prompt):
    matching = [payload for payload in captured[start:] if prompt and prompt in json.dumps(payload)]
    question = re.fullmatch(r"Native Claude fixture question (\d+)\. What changed\?", prompt)
    expected = re.compile(rf"Codex-cycle-{question[1]}-[a-f0-9]{{24}}") if question else None
    evidence = expected is not None and any(expected.search(block) for payload in matching
                                            for block in fixture.text_blocks(payload))
    return len(matching), evidence


class ObservedClaude(fixture.ClaudeTerminal):
    def submit(self, text):
        self.observed_prompt = text
        self.observed_offset = len(getattr(self, "provider_requests", ()))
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
            raise


def main():
    original = fixture.exercise_rounds

    def exercise(claude, codex, anthropic, openai, *args):
        claude.provider_requests = anthropic.captured
        return original(claude, codex, anthropic, openai, *args)

    with patch.object(fixture, "ClaudeTerminal", ObservedClaude), patch.object(fixture, "exercise_rounds", exercise):
        fixture.main()


if __name__ == "__main__":
    main()
