"""Measure selection of pinned packages as an ordinary hosted Windows user."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

from verify_windows_main_marketplace import ASSETS, check_native_host, command, require
from windows_release_lifecycle import CHECKOUTS, PINS
from windows_release_prepare import Builder, PHASE4, PHASE4_ZIP, build, verify_ref

ROOT = Path(__file__).resolve().parents[1]
REF = "refs/heads/ci/phase4-windows-ntfs-selection"
DIAGNOSTICS = ROOT / ".github" / "diagnostics" / "phase4-windows-ntfs-selection"
PACKAGES = {
    "baseline": (CHECKOUTS["beta6"], PINS["beta6"][1]),
    "candidate": (PHASE4, PHASE4_ZIP),
}
INPUTS = {"benchmark.py", "fixture_corpus.py", "verify_report.py", "windows_support.py",
          "baseline.zip", "candidate.zip"}
EXPORT_PATHS = ("LICENSE", "tools/build_plugin.py", "plugins/claudexx")
MAX_REPORT_BYTES = 64 * 1024
STAGES = {"smoke": 120, "large": 720}


def require_host(git):
    expected = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted", "RUNNER_OS": "Windows",
                "RUNNER_ARCH": "X64", "GITHUB_REPOSITORY": "alanperius/claudexx", "GITHUB_REPOSITORY_ID": "1496798655",
                "GITHUB_REF": REF, "GITHUB_EVENT_NAME": "push"}
    require(all(os.environ.get(key) == value for key, value in expected.items()), "hosted-scope")
    require(Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True) == ROOT == Path.cwd().resolve(strict=True),
            "hosted-checkout")
    require(sys.version_info[:3] == (3, 12, 10), "python-pin")
    check_native_host(0x8664)
    head = command("diagnostic-revision", [git, "rev-parse", "HEAD"], ROOT, os.environ)
    require(head.strip() == os.environ["GITHUB_SHA"].encode(), "diagnostic-revision")


def prepare(scratch, git, system):
    system_env = {"SYSTEMROOT": str(system), "WINDIR": str(system), "TEMP": str(scratch), "TMP": str(scratch),
                  "PATH": os.pathsep.join(map(str, (git.parent, system / "System32")))}
    builder = Builder(git, scratch, system_env)
    inputs = scratch / "inputs"
    inputs.mkdir()
    for name in sorted(INPUTS - {"baseline.zip", "candidate.zip"}):
        shutil.copyfile(DIAGNOSTICS / name, inputs / name)
    for variant, (snapshot, digest) in PACKAGES.items():
        revision, _ = snapshot
        verify_ref(builder, ROOT, revision, snapshot)
        with tempfile.TemporaryDirectory(prefix="export-", dir=scratch) as temporary:
            export = Path(temporary)
            bundle = scratch / f"{variant}.tar"
            builder.git(ROOT, "archive", "--format=tar", f"--output={bundle}", revision, "--", *EXPORT_PATHS)
            with tarfile.open(bundle) as archive:
                members = archive.getmembers()
                require(0 < len(members) <= 128 and all(member.isfile() or member.isdir() for member in members),
                        "export-inventory")
                archive.extractall(export, members=members, filter="data")
            build(builder, export, inputs / f"{variant}.zip", digest)
            bundle.unlink()
    _, _, _, _, _, branch, revision, tree = ASSETS["x64"]
    verify_ref(builder, ROOT, revision, (revision, tree))
    for name in ("windows_standard_token.py", "windows_temporary_account.py"):
        relative = f"tests/{name}"
        result = builder.command([*builder.commands, "show", f"{revision}:{relative}"], ROOT, "fixture-source")
        source = result.stdout
        if name == "windows_temporary_account.py":
            old_ref = f"refs/heads/{branch}".encode()
            require(source.count(old_ref) == 1, "fixture-guard-pin")
            source = source.replace(old_ref, REF.encode())
        with (ROOT / relative).open("xb") as file:
            file.write(source)
    return inputs


def digest_inputs(work):
    require(work.resolve(strict=True) == work and {path.name for path in work.iterdir()} == INPUTS, "input-inventory")
    hashes = {}
    for name in sorted(INPUTS):
        path = work / name
        observed = path.lstat()
        require(stat.S_ISREG(observed.st_mode) and not observed.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                "input-file-type")
        with path.open("rb") as stream:
            hashes[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    require(all(hashes[f"{variant}.zip"] == digest for variant, (_, digest) in PACKAGES.items()), "package-sha")
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def guest_preflight(args, root, work):
    from codexp_cli import windows_files as win, windows_peer as peer
    from windows_temporary_account import token_sid

    require(root.resolve(strict=True) == root and win.local_ntfs(work) == work, "guest-ntfs")
    require(Path(os.environ["TMP"]) == root / "tmp" and Path(os.environ["CODEX_HOME"]) == root / "codex",
            "guest-environment")
    with peer.process_token(win.current_process()) as token:
        require(peer.not_elevated(token) and token_sid(token) == args.guest, "guest-identity")
    require(args.canary.parent.parent == root.parent and args.canary.name == "owner-only-canary"
            and args.canary.parent.name.startswith("cx-select-assets-"), "canary-path")
    try:
        with win.opened(args.canary):
            raise RuntimeError("private-staging-accessible")
    except PermissionError as error:
        require(getattr(error, "winerror", None) == 5, "canary-unexpected-denial")
    require(digest_inputs(work) == args.input_sha256, "guest-input-sha")


def run_stage(root, work, stage, timeout, verify_report):
    capture = root / f"{stage}.jsonl"
    diagnostic = root / f"{stage}.stderr"
    temp = work / "temp"
    env = {**os.environ, "TEMP": str(temp), "TMP": str(temp), "TMPDIR": str(temp)}
    env.pop("PYTHONPATH", None)
    timed_out = False
    with capture.open("xb") as output, diagnostic.open("xb") as stderr:
        try:
            result = subprocess.run([sys.executable, "-IB", work / "benchmark.py", "--stage", stage],
                                    cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=output,
                                    stderr=stderr, timeout=timeout, close_fds=True)
            status = result.returncode
        except subprocess.TimeoutExpired:
            status = 124
            timed_out = True
    with capture.open("ab") as output:
        output.write((json.dumps({"exit": status, "stderr_empty": diagnostic.stat().st_size == 0,
                                  "timeout": timed_out}) + "\n").encode())
    require(capture.stat().st_size <= MAX_REPORT_BYTES, f"{stage}-report-size")
    verify_report.verify(capture, stage)


def guest(args):
    root = Path(os.environ["CLAUDEXX_HOSTED_FIXTURE_ROOT"])
    work = root / "benchmark"
    guest_preflight(args, root, work)
    sys.path.insert(0, str(work))
    import verify_report
    require(Path(verify_report.__file__).resolve(strict=True) == work / "verify_report.py",
            "guest-import-identity")
    (work / "temp").mkdir()
    (root / "preflight.ok").write_text("ordinary-user-ntfs-canary-inputs\n", encoding="ascii")
    for stage, timeout in STAGES.items():
        run_stage(root, work, stage, timeout, verify_report)


def show_evidence(root):
    sys.path.insert(0, str(DIAGNOSTICS))
    import verify_report

    witness = root / "preflight.ok"
    preflight = witness.is_file() and witness.stat().st_size <= 64 and (
        witness.read_text(encoding="ascii") == "ordinary-user-ntfs-canary-inputs\n"
    )
    print(json.dumps({"guest_preflight": preflight}), flush=True)
    completed = []
    for stage in STAGES:
        file = root / f"{stage}.jsonl"
        if not file.is_file():
            continue
        require(file.stat().st_size <= MAX_REPORT_BYTES, "guest-report-size")
        try:
            _, messages = verify_report.inspect(file, stage)
        except (AssertionError, KeyError, TypeError, ValueError):
            print(json.dumps({"stage": stage, "report": "invalid"}), flush=True)
            continue
        for message in messages:
            print(json.dumps(message, sort_keys=True), flush=True)
        try:
            verify_report.verify(file, stage)
        except (AssertionError, KeyError, TypeError, ValueError):
            continue
        completed.append(stage)
    return preflight and completed == list(STAGES)


def launch():
    system = Path(os.environ["SYSTEMROOT"])
    git = system.parent / "Program Files" / "Git" / "cmd" / "git.exe"
    require_host(git)
    outcome = None
    with tempfile.TemporaryDirectory(prefix="cx-select-assets-", dir=os.environ["RUNNER_TEMP"]) as temporary:
        scratch = Path(temporary).resolve(strict=True)
        inputs = prepare(scratch, git, system)
        pin = digest_inputs(inputs)
        canary = scratch / "owner-only-canary"
        canary.write_bytes(b"synthetic staging canary")
        require(canary.read_bytes() == b"synthetic staging canary", "creator-canary-read")
        from windows_temporary_account import (
            fixture, guest_directories, require_hosted_fixture, run_on_desktop, temporary_account,
        )

        require_hosted_fixture()
        with temporary_account() as account, guest_directories(account[2]) as (root, env):
            copy = root / "benchmark"
            shutil.copytree(inputs, copy, copy_function=shutil.copyfile)
            require(digest_inputs(copy) == pin, "guest-staging-copy")
            env["CLAUDEXX_PINNED_PYTHON"] = str(Path(sys.executable).resolve(strict=True))
            with fixture.fixture_desktop(account[2]) as desktop:
                arguments = ["--guest", account[2], "--canary", str(canary), "--input-sha256", pin]
                try:
                    outcome = run_on_desktop(account, Path(__file__), arguments, env, desktop, deadline_ms=900_000)
                except TimeoutError:
                    print('{"guest_deadline": true}', flush=True)
            try:
                valid = show_evidence(root)
            except (OSError, RuntimeError, UnicodeError):
                print('{"report_read": false}', flush=True)
                valid = False
    print('{"fixture_removed": true}', flush=True)
    require(outcome == 0 and valid, "ntfs-selection-incomplete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guest")
    parser.add_argument("--canary", type=Path)
    parser.add_argument("--input-sha256")
    args = parser.parse_args()
    if args.guest:
        require(args.canary and args.input_sha256, "guest-arguments")
        guest(args)
    else:
        launch()


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, KeyError, OSError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError) as error:
        number = getattr(error, "winerror", None)
        code = str(error) if type(error) is RuntimeError else ""
        label = code if code.isascii() and len(code) < 70 and code.replace("-", "").isalnum() else None
        print(json.dumps({"failure": type(error).__name__, "guard": label,
                          "winerror": number if type(number) is int else None}), flush=True)
        raise SystemExit(1) from None
