"""Private, forward-only hook observation for a synthetic local Claude session."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
from uuid import uuid4
import zipfile

PYTHON = sys.executable
PACKAGE_PIN = "d1e457d8ce7031c43dd43f377927ad993ef850aa55b6c8895a4d9bae7c798cc4"
CATALOG = Path(sys.argv[2]) / "product/plugins/claudexx"
PACKAGE = Path(sys.argv[2]) / "package.zip"
LIMIT = 1 << 20
HEADER = "[codexp:codex-evidence:v2]"
PROMPTS = {
    "Please answer the fictional rate limit fixture.": "fault",
    "Independent follow up 1.": "ordinary-after-rate-limit",
    "Native Claude fixture question 1. Read the retried update.": "retry",
    "Independent follow up 2.": "ordinary-after-ack",
}


def route_sink(root):
    if (root.parent != Path("/private/tmp") or not root.name.startswith("claudexx-pair-")
            or root.resolve(strict=True) != root):
        return None
    trace = root / "hook-observation"
    for folder in (root, trace):
        info = folder.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            return None
    return trace


def matches_release(package):
    with PACKAGE.open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
        if digest.hexdigest() != PACKAGE_PIN:
            return False
    with zipfile.ZipFile(PACKAGE) as archive:
        members = archive.infolist()
        expected = {member.filename for member in members}
        if len(members) != 32 or len(expected) != 32:
            return False
        allowed_directories = {parent for member in expected for parent in Path(member).parents}
        observed = set()
        for directory, folders, files in os.walk(package, followlinks=False):
            folder = Path(directory)
            for name in folders:
                child = folder / name
                if child.is_symlink() or child.relative_to(package) not in allowed_directories:
                    return False
            observed.update((folder / name).relative_to(package).as_posix() for name in files)
        if observed != expected:
            return False
        for member in members:
            actual = package / member.filename
            info = actual.lstat()
            actual_mode = stat.S_IMODE(info.st_mode)
            expected_mode = stat.S_IMODE(member.external_attr >> 16)
            if (not stat.S_ISREG(info.st_mode) or actual.resolve(strict=True) != actual
                    or (actual_mode & 0o700) != (expected_mode & 0o700) or (actual_mode & ~expected_mode)
                    or info.st_size != member.file_size or actual.read_bytes() != archive.read(member)):
                return False
    return True


def fixture_guard(root, args):
    if not args or args[-1] != "_plugin-return-hook":
        return "other-invocation"
    if len(args) != 4 or args[:2] != ["-I", "-B"]:
        return "unexpected-argument-shape"
    source = Path(args[2])
    if not source.is_absolute() or ".." in source.parts:
        return "source-not-physical"
    profile = Path(os.environ.get("CLAUDE_CONFIG_DIR", ""))
    if profile != root / "claude-fixture":
        return "unexpected-profile"
    if source.name != "codexp.py" or source.parent.name != "bin":
        return "unrecognized-entrypoint"
    candidates = {
        CATALOG: "local-catalog",
        profile / "plugins/cache/claudexx-marketplace/claudexx/0.3.0-beta.6": "cache",
        profile / "plugins/marketplaces/claudexx-marketplace/plugins/claudexx": "marketplace-checkout",
    }
    location = candidates.get(source.parent.parent)
    if location is None:
        return "source-outside-allowed-fixture-roots"
    if source.resolve(strict=True) != source:
        return "source-not-physical"
    if not matches_release(source.parent.parent):
        return "package-pin"
    return "accepted-" + location


def unique_object(entries):
    value = {}
    for key, entry in entries:
        if key in value:
            raise ValueError("Duplicate JSON key.")
        value[key] = entry
    return value


def parse_one(stream):
    stream.seek(0)
    data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        return "too-large", None
    if not data.strip():
        return "empty", {}
    try:
        value = json.loads(data, object_pairs_hook=unique_object)
    except (UnicodeError, ValueError):
        return "invalid", None
    return ("json", value) if isinstance(value, dict) else ("invalid", None)


def observation(trace, request, stdout_kind, payload, status):
    if not isinstance(request, dict) or request.get("hook_event_name") != "UserPromptSubmit":
        return None
    prompt = request.get("prompt")
    phase = PROMPTS.get(prompt) if isinstance(prompt, str) else None
    if phase is None:
        return None
    witness = json.loads((trace / "witness.json").read_bytes())
    marker = witness["marker"]
    if request.get("session_id") != witness["session"] or not re.fullmatch(r"Codex-cycle-1-[a-f0-9]{24}", marker):
        return None
    payload = payload or {}
    hook_output = payload.get("hookSpecificOutput", {})
    if (not isinstance(hook_output, dict)
            or ("additionalContext" in hook_output and not isinstance(hook_output["additionalContext"], str))
            or ("systemMessage" in payload and not isinstance(payload["systemMessage"], str))):
        stdout_kind = "invalid"
        hook_output, payload = {}, {}
    context = hook_output.get("additionalContext", "")
    system = payload.get("systemMessage", "")
    return {
        "phase": phase, "status": status, "stdout": stdout_kind,
        "context": "additionalContext" in hook_output, "marker_count": context.count(marker),
        "evidence_header": HEADER in context, "system_message": "systemMessage" in payload,
        "system_marker_count": system.count(marker), "system_evidence_header": HEADER in system,
    }


def emit(trace, report, *, prefix="observation"):
    name = prefix + "-" + uuid4().hex
    scratch = trace / (name + ".pending")
    with scratch.open("x", encoding="ascii") as output:
        json.dump(report, output, sort_keys=True)
    scratch.replace(trace / (name + ".json"))


def route_outcome(trace, report):
    try:
        emit(trace, report, prefix="route")
    except (OSError, ValueError):
        pass


def request_shape(request, witness):
    if not isinstance(request, dict):
        return {"event": "unavailable", "draft": "unavailable", "session_matches": False}
    event = request.get("hook_event_name")
    prompt = request.get("prompt")
    phase = PROMPTS.get(prompt) if isinstance(prompt, str) else None
    if isinstance(prompt, str):
        draft = "exact" if phase else "contained" if any(item in prompt for item in PROMPTS) else "different"
    else:
        draft = "unavailable"
    return {"event": event if isinstance(event, str) and event in {"UserPromptSubmit", "SessionStart", "FixtureRouteProbe"} else "other",
            "draft": draft,
            "session_matches": bool(witness and request.get("session_id") == witness.get("session"))}


def main(root, args):
    trace = None
    try:
        trace = route_sink(root)
        guard = fixture_guard(root, args) if trace is not None else "sink-rejected"
    except (OSError, ValueError):
        guard = "guard-error"
    if guard not in {"accepted-cache", "accepted-local-catalog", "accepted-marketplace-checkout"}:
        if trace is not None:
            route_outcome(trace, {"stage": "pass-through", "guard": guard})
        os.execv(PYTHON, [PYTHON, *args])
    route_outcome(trace, {"stage": "entry", "guard": guard})
    with tempfile.TemporaryFile(dir=trace) as inbound, tempfile.TemporaryFile(dir=trace) as outbound:
        shutil.copyfileobj(sys.stdin.buffer, inbound)
        inbound.seek(0)
        try:
            result = subprocess.run([PYTHON, *args], stdin=inbound, stdout=outbound, timeout=4.5)
            status = result.returncode
        except subprocess.TimeoutExpired:
            status = 124
        outbound.seek(0)
        shutil.copyfileobj(outbound, sys.stdout.buffer)
        sys.stdout.buffer.flush()
        outcome = {"stage": "forwarded", "guard": guard, "status": status, "observed": False}
        try:
            stdin_kind, request = parse_one(inbound)
            stdout_kind, response = parse_one(outbound)
            outcome.update({"stdin": stdin_kind, "stdout": stdout_kind})
            witness_path = trace / "witness.json"
            witness = json.loads(witness_path.read_bytes()) if witness_path.is_file() else {}
            outcome.update(request_shape(request, witness))
            report = observation(trace, request, stdout_kind, response, status)
            if report is not None:
                emit(trace, report)
                outcome["observed"] = True
        except (KeyError, OSError, TypeError, ValueError):
            outcome["observation_error"] = True
        route_outcome(trace, outcome)
    if status < 0:
        signum = -status
        if signum not in {signal.SIGKILL, signal.SIGSTOP}:
            signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)
        return 128 + signum
    return status


if __name__ == "__main__":
    lab = Path(sys.argv[2])
    if not (lab.parent == Path("/private/tmp") and lab.name.startswith("cx-redact.")
            and lab.resolve(strict=True) == lab and lab.stat().st_uid == os.getuid()
            and stat.S_IMODE(lab.stat().st_mode) == 0o700):
        raise SystemExit(2)
    raise SystemExit(main(Path(sys.argv[1]), sys.argv[3:]))
