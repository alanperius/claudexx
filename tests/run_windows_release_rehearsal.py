"""Run an exact local-catalog release rehearsal on a disposable native Windows runner."""

import argparse
from contextlib import redirect_stdout
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile

import windows_release_lifecycle as lifecycle
import windows_release_prepare as snapshots
from verify_windows_main_marketplace import asset_hashes, command, prepare, require, verify_guest_inputs

ROOT = Path(__file__).resolve().parents[1]
REF = "refs/heads/ci/phase4-windows-arm64-release-rehearsal"
ASSET_CASE = "arm64"
INPUT_NAMES = {"catalog.bundle", *(f"{name}.zip" for name in lifecycle.PINS)}


def git_executable():
    return Path(os.environ["SYSTEMROOT"]).parent / "Program Files" / "Git" / "cmd" / "git.exe"


def input_hashes(folder):
    require(folder.resolve(strict=True) == folder and {path.name for path in folder.iterdir()} == INPUT_NAMES,
            "input-inventory")
    entries = {}
    for filename in sorted(INPUT_NAMES):
        path = folder / filename
        observed = path.lstat()
        require(stat.S_ISREG(observed.st_mode) and not observed.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                "input-file-type")
        with path.open("rb") as stream:
            entries[filename] = hashlib.file_digest(stream, "sha256").hexdigest()
    require(all(entries[f"{name}.zip"] == digest for name, (_, digest) in lifecycle.PINS.items()),
            "input-snapshot-sha")
    return entries


def guest(args):
    home = Path(os.environ["CLAUDEXX_HOSTED_FIXTURE_ROOT"]).resolve(strict=True)
    require(args.report == home / "result.txt" and Path(os.environ["CODEX_HOME"]) == home / "codex",
            "guest-rehearsal-root")
    with args.report.open("x", encoding="utf-8", buffering=1) as report, redirect_stdout(report):
        try:
            verify_guest_inputs(args, home)
            manifest = (home / "input.json").read_bytes()
            require(hashlib.sha256(manifest).hexdigest() == args.input_sha256, "guest-input-manifest")
            require(input_hashes(home / "input") == json.loads(manifest), "guest-input-sha")
            lifecycle.main(home, args.codex, args.claude, git_executable())
        except RuntimeError as error:
            label = str(error)
            if label.isascii() and len(label) <= 100 and label.replace("-", "").isalnum():
                print("Guest rehearsal guard:", label, flush=True)
            else:
                print("Guest rehearsal stopped:", type(error).__name__, flush=True)
            raise SystemExit(1) from None
        except (AssertionError, KeyError, TypeError, OSError, ValueError, subprocess.SubprocessError) as error:
            label = str(error)
            if isinstance(error, AssertionError) and label.isascii() and len(label) <= 100 and label.replace("-", "").isalnum():
                print("Guest rehearsal check:", label, flush=True)
            else:
                print("Guest rehearsal stopped:", type(error).__name__, flush=True)
            raise SystemExit(1) from None


def require_host():
    expected = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted", "RUNNER_OS": "Windows",
                "RUNNER_ARCH": ASSET_CASE.upper(), "GITHUB_REPOSITORY": "alanperius/claudexx", "GITHUB_REPOSITORY_ID": "1496798655",
                "GITHUB_REF": REF, "GITHUB_EVENT_NAME": "push"}
    require(all(os.environ.get(key) == value for key, value in expected.items()), "hosted-rehearsal-scope")
    require(Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True) == ROOT == Path.cwd().resolve(strict=True),
            "hosted-rehearsal-checkout")
    result = command("rehearsal-head", [git_executable(), "rev-parse", "HEAD"], ROOT, os.environ)
    require(result.strip() == os.environ["GITHUB_SHA"].encode(), "rehearsal-head-pin")


def launch():
    require_host()
    with tempfile.TemporaryDirectory(prefix="cx-market-assets-", dir=os.environ["RUNNER_TEMP"]) as temporary:
        scratch = Path(temporary).resolve(strict=True)
        system = Path(os.environ["SYSTEMROOT"])
        author_env = {"SYSTEMROOT": str(system), "WINDIR": str(system), "TEMP": str(scratch), "TMP": str(scratch),
                      "PATH": os.pathsep.join(map(str, (git_executable().parent, system / "System32")))}
        source = snapshots.prepare(ROOT, scratch, git_executable(), author_env)
        catalog_manifest = json.dumps(input_hashes(source), sort_keys=True).encode()
        codex, claude = prepare(ASSET_CASE, scratch, os.environ, fixture_ref=REF)
        assets = scratch / "assets"
        binaries = asset_hashes(assets)
        binary_manifest = json.dumps(binaries, sort_keys=True).encode()
        canary = scratch / "owner-only-canary"
        canary.write_bytes(b"synthetic staging canary")
        require(canary.read_bytes() == b"synthetic staging canary", "rehearsal-canary-creator")
        from windows_temporary_account import fixture, guest_directories, require_hosted_fixture, run_on_desktop, temporary_account

        require_hosted_fixture()
        with temporary_account() as account, guest_directories(account[2]) as (home, env):
            copy = home / "assets"
            shutil.copytree(assets, copy, copy_function=shutil.copyfile)
            shipped = home / "input"
            shutil.copytree(source, shipped, copy_function=shutil.copyfile)
            require(asset_hashes(copy) == binaries, "rehearsal-copied-binaries")
            require(json.dumps(input_hashes(shipped), sort_keys=True).encode() == catalog_manifest,
                    "rehearsal-copied-input")
            (home / "assets.json").write_bytes(binary_manifest)
            (home / "input.json").write_bytes(catalog_manifest)
            with fixture.fixture_desktop(account[2]) as desktop:
                report = home / "result.txt"
                args = ["--guest", "--report", str(report), "--codex", str(copy / codex.relative_to(assets)),
                        "--claude", str(copy / claude.relative_to(assets)), "--canary", str(canary),
                        "--assets-sha256", hashlib.sha256(binary_manifest).hexdigest(),
                        "--input-sha256", hashlib.sha256(catalog_manifest).hexdigest()]
                status = run_on_desktop(account, Path(__file__), args, env, desktop, deadline_ms=420_000)
                if report.is_file() and report.stat().st_size <= 16_384:
                    print(report.read_text(encoding="utf-8"), end="")
                require(status == 0 and report.is_file() and report.stat().st_size <= 16_384, "rehearsal-guest-outcome")
    print("Disposable Windows rehearsal account and profiles cleaned.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guest", action="store_true")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--claude", type=Path)
    parser.add_argument("--canary", type=Path)
    parser.add_argument("--assets-sha256")
    parser.add_argument("--input-sha256")
    args = parser.parse_args()
    args.architecture = ASSET_CASE
    if args.guest:
        require(all((args.report, args.codex, args.claude, args.canary, args.assets_sha256, args.input_sha256)),
                "rehearsal-guest-arguments")
        guest(args)
    else:
        launch()


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError) as error:
        label = str(error)
        if label.isascii() and len(label) <= 100 and label.replace("-", "").isalnum():
            raise SystemExit(label) from None
        raise SystemExit(f"Windows rehearsal stopped ({type(error).__name__}).") from None
    except (OSError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Windows rehearsal stopped ({type(error).__name__}).") from None
