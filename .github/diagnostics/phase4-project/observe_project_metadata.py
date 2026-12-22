"""Verify recognizable synthetic Git metadata at the loopback evidence boundaries."""

import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from unittest.mock import patch

from codexp_cli import bridge
import native_agent_pair as pair

TOKEN = "ghp_" + "fictionalprojectmetadatafixture"
LOCAL_BRANCH = "topic/" + TOKEN
VISIBLE_BRANCH = "topic/[credencial omitida]"
FORWARD = "Historical evidence. Current Git state (ownership not inferred): "
RETURN = '{"verified_projects": '
environment = pair.native_environment
exercise = pair.exercise_rounds
wait = pair.wait_for_armed_receipt


def git_workspace(root, binary, port):
    env, workspace, profile = environment(root, binary, port)
    assert workspace.parent == root and root.parent == Path("/private/tmp")
    operations = (["init", "-q", "--template=", "-b", LOCAL_BRANCH],
                  ["commit", "--allow-empty", "--no-gpg-sign", "-qm", "Synthetic project metadata fixture"])
    for args in operations:
        subprocess.run(["/usr/bin/git", "-c", "user.name=Claudexx Fixture",
                        "-c", "user.email=fixture@example.invalid", *args],
                       cwd=workspace, env=env, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=7, check=True)
    ref = subprocess.check_output(["/usr/bin/git", "branch", "--show-current"], cwd=workspace,
                                  env=env, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  timeout=7, text=True).strip()
    assert ref == LOCAL_BRANCH
    return env, workspace, profile


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def contains_sanitized_project(projects, local):
    for project in projects:
        if project.get("branch") == VISIBLE_BRANCH:
            assert project["root"] == local["root"] and project["head"] == local["head"]
            assert project["status_verified"] is True
            return True
    return False


round_receipts = []


def inspect_ready(binding, prev, thread, drain, *args, **kwargs):
    receipt = wait(binding, prev, thread, drain, *args, **kwargs)
    state = json.loads(binding.read_bytes())
    value = bridge.packet(binding.parent, state["uuid"], receipt)
    assert TOKEN not in json.dumps(value, ensure_ascii=False)
    round_receipts.append(value["verified_projects"])
    return receipt


def inspect_rounds(claude, codex, anthropic, openai, binding, board, sid, thread, rounds):
    saved = json.loads(binding.read_bytes())
    expected, = [project for project in saved["projects"] if project["branch"] == LOCAL_BRANCH]
    exercise(claude, codex, anthropic, openai, binding, board, sid, thread, rounds)
    assert rounds == len(round_receipts) == 2
    assert round_receipts[0] == [] and contains_sanitized_project(round_receipts[1], expected)
    read = json.JSONDecoder()
    codex_blocks = [value for request in openai.received for value in strings(request) if FORWARD in value]
    assert codex_blocks and all(TOKEN not in block for block in codex_blocks)
    assert any(contains_sanitized_project(read.raw_decode(block.split(FORWARD, 1)[1])[0], expected)
               for block in codex_blocks)
    claude_blocks = [block for request in anthropic.captured for block in pair.text_blocks(request) if RETURN in block]
    assert claude_blocks and all(TOKEN not in block for block in claude_blocks)
    assert any(contains_sanitized_project(read.raw_decode(block[block.index(RETURN):])[0]["verified_projects"],
                                         expected) for block in claude_blocks)
    final = json.loads(binding.read_bytes())
    assert final["thread_id"] == thread and any(project["branch"] == LOCAL_BRANCH for project in final["projects"])
    print("Verified local Git ref and persisted routing metadata. Recognized marker absent in "
          "native Codex and Claude loopback evidence; revision, workspace and status preserved.", flush=True)


wrapper, claude = map(Path, sys.argv[1:])
sys.argv = [str(wrapper), str(claude)]
with (patch.object(pair, "native_environment", git_workspace),
      patch.object(pair, "wait_for_armed_receipt", inspect_ready),
      patch.object(pair, "exercise_rounds", inspect_rounds)):
    runpy.run_path(str(wrapper), run_name="__main__")
