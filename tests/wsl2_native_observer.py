"""Classify failures in the pinned paired-agent fixture without logging its data."""

import argparse
from contextlib import suppress
import json
from pathlib import Path
import re
import sys
import time
from unittest.mock import patch

import native_agent_pair as fixture
import pyte


MODEL_SCREENS = ("marker recovery", "ordinary follow-up", "independent Claude decision")
INPUT_SCREENS = ("ready composer", "visible draft")
BLOCKERS = ("quick safety check", "do you want to use this api key?", "esc to interrupt")
QUESTION = re.compile(r"Native Claude fixture question (\d+)\. What changed\?")
CODEX_MODAL = ("1 hook is new or changed", "approve this request", "confirm $to-claude", "do you trust this",
               "this conversation is open in another app", "use session directory", "esc to interrupt")
CODEX_SKILL = "$claudexx:to-claude"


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


class ObservedCodex(fixture.Terminal):
    def __init__(self, binary, thread, cwd, env):
        self.fixture_thread = thread
        self.fixture_server = binary, cwd, env
        super().__init__(binary, thread, cwd, env)
        self.screen = pyte.Screen(132, 40)
        self.stream = pyte.ByteStream(self.screen)
        self.selected_skill_pending = False

    def drain(self):
        offset = len(self.output)
        super().drain()
        if len(self.output) != offset:
            self.stream.feed(bytes(self.output[offset:]))

    def composer_contains(self, command):
        cursor = self.screen.cursor
        display = self.screen.display
        row = display[cursor.y].rstrip()
        modal = any(heading in line.lower() for line in display for heading in CODEX_MODAL)
        return not modal and row.lstrip() == f"› {command}" and cursor.x >= len(row)

    def prompt(self, text):
        if text != "$to-claude":
            return super().prompt(text)
        self.drain()
        if self.composer_contains(text) or self.composer_contains(CODEX_SKILL):
            raise AssertionError("The WSL2 Codex composer already contained the fixture command.")
        self.send(text.encode())
        deadline = time.monotonic() + 16
        fresh = False
        while time.monotonic() < deadline:
            offset = len(self.output)
            self.drain()
            fresh = fresh or len(self.output) != offset
            if fresh and self.composer_contains(CODEX_SKILL):
                # The editor may already have expanded the command selection.
                return
            if fresh and self.composer_contains(text):
                self.drain()
                if self.composer_contains(CODEX_SKILL):
                    return
                if self.composer_contains(text):
                    self.send(b"\r")
                    return
        raise AssertionError("The WSL2 Codex composer lost the verified fixture command.")

    def wait(self, marker, *, after=0, timeout=16):
        if marker != CODEX_SKILL.encode():
            return super().wait(marker, after=after, timeout=timeout)
        deadline = time.monotonic() + timeout
        since = None
        while time.monotonic() < deadline:
            self.drain()
            if len(self.output) > after and self.composer_contains(CODEX_SKILL):
                now = time.monotonic()
                if since is None:
                    since = now
                elif now - since >= 0.3:
                    self.selected_skill_pending = True
                    return
            else:
                since = None
        raise AssertionError("The WSL2 Codex composer did not select the qualified fixture skill.")

    def send(self, value):
        if value == b"\r" and self.selected_skill_pending:
            self.selected_skill_pending = False
            self.drain()
            if not self.composer_contains(CODEX_SKILL):
                raise AssertionError("The selected WSL2 Codex skill changed before submission.")
        return super().send(value)

    def marker_in_finalized_history(self, marker):
        binary, workspace, env = self.fixture_server
        home = fixture.codexp.codex_home(env["CODEX_HOME"])
        endpoint = fixture.codexp.transport.daemon_socket(home)
        if not endpoint:
            raise AssertionError("WSL2 history diagnostic requires the fixture daemon.")
        with (patch.object(fixture.codexp.transport, "daemon_socket", return_value=endpoint),
              fixture.codexp.AppServer(binary, workspace, env, use_daemon=True,
                                       deadline=time.monotonic() + 5) as server):
            turns = server.request("thread/turns/list", {"threadId": self.fixture_thread, "limit": 10,
                                                        "sortDirection": "desc", "itemsView": "full"})["data"]
        return any(marker in json.dumps(turn) and turn.get("status") == "completed" for turn in turns)


class ObservedClaude(fixture.ClaudeTerminal):
    def wait_for_matching_return(self, number):
        updates = self.codex_requests[-1:]
        marker = re.search(rf"Codex-cycle-{number}-[a-f0-9]{{24}}", json.dumps(updates))
        if not marker:
            raise AssertionError(f"WSL2 round {number} has no verified Codex fixture update.")
        prior = getattr(self, "previous_round_receipt", None)
        deadline = time.monotonic() + 8
        facts = {}
        while time.monotonic() < deadline:
            self.drain()
            state = json.loads(self.bridge_binding.read_bytes())
            receipt = (state.get("return_pending") or {}).get("receipt")
            try:
                facts = packet_indicators(self.bridge_binding, receipt, prior, marker[0])
            except FileNotFoundError:
                # The current packet may change under us while the bridge compacts old receipts.
                continue
            facts["was_armed"] = bool(receipt and receipt == state.get("next_prompt_receipt") == state.get("resume_receipt"))
            if facts["was_armed"] and facts["marker_in_active_packet"] and not facts["same_receipt_as_previous_round"]:
                self.previous_round_receipt = receipt
                self.before_turn = state
                self.packet_facts = {"round": number} | facts
                return
        print("WSL2 packet before the ordinary Claude message: " + json.dumps({"round": number} | facts), flush=True)
        with suppress(Exception):
            final_history = self.codex_terminal.marker_in_finalized_history(marker[0])
            print(f"WSL2 marker in finalized App Server history after the packet timeout: {final_history}", flush=True)
        raise AssertionError("WSL2 did not publish a fresh matching return receipt.")

    def submit(self, text):
        self.observed_prompt = text
        self.observed_offset = len(getattr(self, "provider_requests", ()))
        self.before_turn = {}
        self.packet_facts = {}
        if question := QUESTION.fullmatch(text):
            self.wait_for_matching_return(int(question[1]))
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


def mounted_environment(workspace, windows_root):
    from wsl2_drvfs_probe import require_fixture_mount

    workspace = Path(workspace)
    require_fixture_mount(workspace.parent, windows_root)
    if workspace.name != "workspace with spaces" or workspace.is_symlink() or not workspace.is_dir():
        raise ValueError("The mounted workspace is not the expected test directory.")
    original_environment = fixture.native_environment

    def use_workspace(root, binary, port):
        environment, local_workspace, native = original_environment(root, binary, port)
        state_roots = [Path(environment[name]) for name in ("HOME", "CODEXP_HOME", "CODEX_HOME")]
        if workspace.stat().st_dev == root.stat().st_dev or not all(path.is_relative_to(root) for path in state_roots):
            raise ValueError("Expected guest-only private state and a Windows-backed workspace.")
        config = native / "config.toml"
        old = f"[projects.{json.dumps(str(local_workspace))}]"
        current = config.read_text()
        if current.count(old) != 1:
            raise ValueError("The test workspace configuration is missing or ambiguous.")
        config.write_text(current.replace(old, f"[projects.{json.dumps(str(workspace))}]"))
        environment["CODEXP_WORKSPACE"] = str(workspace)
        print("Both CLIs use the dedicated Windows-backed project with private state on guest ext4.", flush=True)
        return environment, workspace, native

    return use_workspace


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--drvfs-workspace", nargs=2)
    settings, forwarded = parser.parse_known_args()
    environment = mounted_environment(*settings.drvfs_workspace) if settings.drvfs_workspace else fixture.native_environment
    original = fixture.exercise_rounds

    def exercise(claude, codex, anthropic, openai, binding, *args):
        claude.provider_requests = anthropic.captured
        claude.codex_requests = openai.received
        claude.codex_terminal = codex
        claude.bridge_binding = binding
        return original(claude, codex, anthropic, openai, binding, *args)

    with (patch.object(sys, "argv", [sys.argv[0], *forwarded]),
          patch.object(fixture, "native_environment", environment),
          patch.object(fixture, "ROOT", Path.cwd()), patch.object(fixture, "ClaudeTerminal", ObservedClaude),
          patch.object(fixture, "Terminal", ObservedCodex),
          patch.object(fixture, "exercise_rounds", exercise)):
        fixture.main()


if __name__ == "__main__":
    main()
