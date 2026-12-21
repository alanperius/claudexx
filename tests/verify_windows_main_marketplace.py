"""Install the exact public main catalog as an ordinary hosted Windows user."""

import argparse
from contextlib import contextmanager, redirect_stdout
import ctypes
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import stat
import subprocess
import sys
import sysconfig
import tempfile
import zipfile

from codexp_cli.package_files import PLUGIN, read_member

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/alanperius/claudexx.git"
REF = "refs/heads/ci/beta6-postmerge-windows-marketplace"
COMMIT = "01ff9d1095d8a84acca463505d1dd94ebc58bdfe"
TREE = "b6b417a9998f022203793be74be88b46793cc344"
ARCHIVE = "18fe885ddfec28c526f084ab3a4bbbac7cdfd0f1c88b6e983dd0410bb0a95a59"
CACHE = "63ee6f387862acac6b935020d9bab1bf04b223ceb2aac1049eb870df3f1eea37"
VERSION = "0.3.0-beta.6"
NAMES = {path.as_posix() for path in PLUGIN}
ASSETS = {
    "x64": (
        "win-amd64", 0x8664, "x86_64-pc-windows-msvc",
        "b46485bda8f31d2368e59f6afab21dacc0497b2324c72c64ed36e3cbc017ba64",
        "b5a0a64845ce97f00069a31c10278ac5eb66dab56f186e53cd33a12ff66ea7d6",
        "feature/beta6-windows", "5d143fc858cdc5a9158f22538e23641b1e59abce",
        "c49cf19e28a23af4a87b8b16de204637f480789a",
    ),
    "arm64": (
        "win-arm64", 0xaa64, "aarch64-pc-windows-msvc",
        "278d697205e3da28496d9178b88522d2bb098b8b7035124eb30f65f17c5a3600",
        "82d18669e7130355f70e15b31f399a94f9c41aa1822874bedfed7ae078a4c07b",
        "ci/windows-arm64-runtime", "41f05bbc53028e51657b9ed40a8f794843a25040",
        "5bd0e54d12d5b6a4142684e3bbf09e2d28ee4943",
    ),
}


def require(condition, label):
    if not condition:
        raise RuntimeError(label)


@contextmanager
def stage(label):
    print(f"{label} begin", flush=True)
    try:
        yield
    except OSError as error:
        number = getattr(error, "winerror", None)
        if type(number) is int:
            print(f"{label} winerror-{number}", flush=True)
        raise
    print(f"{label} ok", flush=True)


def command(label, arguments, directory, env, *, timeout=60, limit=65536):
    with tempfile.TemporaryFile() as output:
        try:
            result = subprocess.run(arguments, cwd=directory, env=env, stdin=subprocess.DEVNULL,
                                    stdout=output, stderr=subprocess.STDOUT, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"{label}-timeout") from None
        require(result.returncode == 0, f"{label}-exit-{result.returncode}")
        output.seek(0)
        data = output.read(limit + 1)
    require(len(data) <= limit, f"{label}-output-size")
    return data


def package(path):
    require(hashlib.sha256(path.read_bytes()).hexdigest() == ARCHIVE, "archive-sha")
    with zipfile.ZipFile(path) as archive:
        require(len(archive.namelist()) == len(NAMES) == 32 and set(archive.namelist()) == NAMES,
                "archive-inventory")
        for name in NAMES:
            expected = 0o755 if name == "bin/codexp" else 0o644
            require(stat.S_IMODE(archive.getinfo(name).external_attr >> 16) == expected, "archive-mode")
        return {name: archive.read(name) for name in NAMES}


def verify_inventory(directory, expected):
    require(directory.resolve(strict=True) == directory, "package-physical-directory")
    inventory = set()
    for path in directory.rglob("*"):
        attributes = path.lstat().st_file_attributes
        require(not attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT, "package-reparse")
        if path.is_file():
            inventory.add(path.relative_to(directory).as_posix())
    require(inventory == expected.keys(), "package-inventory")
    digest = hashlib.sha256()
    for path in sorted(map(PureWindowsPath, inventory)):
        name = path.as_posix()
        data = read_member(directory, Path(name))
        require(data == expected[name], "package-bytes")
        digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    require(digest.hexdigest() == CACHE, "package-cache-digest")


def public_head(data):
    require(len(data.splitlines()) == 3 and set(data.splitlines()) == {
        b"ref: refs/heads/main\tHEAD",
        f"{COMMIT}\tHEAD".encode(),
        f"{COMMIT}\trefs/heads/main".encode(),
    }, "public-default-head")


def verify_source(label, metadata, expected):
    require(isinstance(metadata, dict), f"{label}-source-schema")
    path = metadata.get("source") if label == "codex" else metadata.get("path")
    kind = metadata.get("sourceType") if label == "codex" else metadata.get("source")
    require(kind == ("local" if label == "codex" else "directory") and isinstance(path, str),
            f"{label}-local-source")
    require(Path(path).is_absolute() and Path(path).resolve(strict=True).samefile(expected),
            f"{label}-source-identity")


def asset_hashes(directory):
    require(directory.resolve(strict=True) == directory, "asset-physical-directory")
    hashes = {}
    for path in directory.rglob("*"):
        observed = path.lstat()
        require(not observed.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT, "asset-reparse")
        if stat.S_ISDIR(observed.st_mode):
            continue
        require(stat.S_ISREG(observed.st_mode), "asset-file-type")
        with path.open("rb") as stream:
            hashes[path.relative_to(directory).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    require(bool(hashes), "asset-inventory-empty")
    return hashes


def verify_guest_inputs(args, root):
    from codexp_cli.windows_files import opened

    with stage("private-staging-canary"):
        require(args.canary.parent.parent == root.parent and args.canary.name == "owner-only-canary"
                and args.canary.parent.name.startswith("cx-market-assets-"), "canary-path")
        try:
            with opened(args.canary):
                raise RuntimeError("private-staging-accessible")
        except PermissionError as error:
            require(getattr(error, "winerror", None) == 5, "canary-unexpected-denial")
    with stage("guest-asset-read"):
        assets = root / "assets"
        require(args.codex.is_relative_to(assets / "codex") and args.claude == assets / "claude.exe"
                and all(path.resolve(strict=True) == path for path in (args.codex, args.claude)),
                "guest-binary-path")
        manifest = (root / "assets.json").read_bytes()
        require(hashlib.sha256(manifest).hexdigest() == args.assets_sha256, "guest-manifest-sha")
        require(asset_hashes(assets) == json.loads(manifest), "guest-asset-bytes")
        for path in (args.codex, args.claude):
            check_machine(path, ASSETS[args.architecture][1])


def install(args, root):
    verify_guest_inputs(args, root)
    workspace = root / "workspace"
    workspace.mkdir()
    work = root / "public HTTPS fixture"
    work.mkdir()
    checkout = work / "direct-checkout"
    git = Path(os.environ["SYSTEMROOT"]).parent / "Program Files" / "Git" / "cmd" / "git.exe"
    require(git.is_file(), "native-git")
    config = work / "gitconfig"
    config.write_text("[credential]\n\thelper =\n[core]\n\tautocrlf = true\n\teol = crlf\n", encoding="ascii")
    env = {
        **os.environ, "PATH": os.pathsep.join((str(git.parent), os.environ["PATH"])),
        "GIT_ALLOW_PROTOCOL": "https", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(config),
        "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never",
        "DISABLE_TELEMETRY": "1", "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "OPENAI_BASE_URL": "http://127.0.0.1:1/v1", "ANTHROPIC_BASE_URL": "http://127.0.0.1:1",
    }
    query = [git, "ls-remote", "--exit-code", "--symref", REPO, "HEAD", "refs/heads/main"]
    with stage("checkout"):
        public_head(command("public-head-before", query, workspace, env))
        require(command("pre-checkout-crlf-policy", [git, "config", "--type=bool", "--get", "core.autocrlf"],
                        workspace, env).strip() == b"true", "pre-checkout-crlf")
        command("git-anonymous-checkout", [git, "clone", "--quiet", "--single-branch", "--depth", "1",
                                         "--no-tags", "--branch", "main", REPO, checkout], workspace, env)
        require(command("checkout-revision", [git, "rev-parse", "HEAD", "HEAD^{tree}"], checkout, env).splitlines()
                == [COMMIT.encode(), TREE.encode()], "checkout-pins")
        require(command("git-launcher-mode", [git, "ls-tree", "HEAD", "--", "plugins/claudexx/bin/codexp"],
                        checkout, env).startswith(b"100755 blob "), "git-launcher-mode")
        expected = package(root / "package.zip")
        verify_inventory(checkout / "plugins" / "claudexx", expected)

    local = {**env, "GIT_ALLOW_PROTOCOL": "file"}
    for label, binary, home, catalog, action, version in (
        ("codex", args.codex, "CODEX_HOME", "claudexx-local", "add", b"codex-cli 0.178.0"),
        ("claude", args.claude, "CLAUDE_CONFIG_DIR", "claudexx-marketplace", "install", b"2.1.347 (Claude Code)"),
    ):
        profile = work / label
        profile.mkdir()
        vendor = {**local, home: str(profile)}
        if label == "claude":
            other = work / "claude-codex-unused"
            other.mkdir()
            vendor["CODEX_HOME"] = str(other)
        require(not list(profile.iterdir()), f"{label}-empty-profile")
        short_version = b"0.178.0" if label == "codex" else b"2.1.347"
        with stage(f"{label}-version"):
            require(command(f"{label}-version", [binary, "--version"], workspace, vendor).strip()
                    in (version, short_version), f"{label}-cli-version")
        identity = f"claudexx@{catalog}"
        with stage(f"{label}-install"):
            command(f"{label}-marketplace-add", [binary, "plugin", "marketplace", "add", checkout], workspace, vendor)
            command(f"{label}-plugin-install", [binary, "plugin", action, identity], workspace, vendor)
        cache = profile / "plugins" / "cache" / catalog / "claudexx" / VERSION
        verify_inventory(cache, expected)
        if label == "codex":
            listing = json.loads(command("codex-installed-list", [binary, "plugin", "list", "--json",
                                                                  "--marketplace", catalog], workspace, vendor))
            entry, = [item for item in listing["installed"] if item["pluginId"] == identity]
            require(entry["enabled"] is True and entry["installed"] is True and entry["version"] == VERSION,
                    "codex-installed-plugin")
            verify_source(label, entry["marketplaceSource"], checkout)
        else:
            listing = json.loads(command("claude-installed-list", [binary, "plugin", "list", "--json"],
                                         workspace, vendor))
            entry, = [item for item in listing if item.get("id", item.get("name")) == identity]
            options = json.loads((profile / "settings.json").read_bytes())
            require(entry["version"] == VERSION and Path(entry["installPath"]).samefile(cache)
                    and (entry.get("enabled") is True or options["enabledPlugins"][identity] is True),
                    "claude-installed-plugin")
            marketplaces = json.loads((profile / "plugins" / "known_marketplaces.json").read_bytes())
            verify_source(label, marketplaces[catalog]["source"], checkout)

    require(not command("clean-public-checkout", [git, "status", "--porcelain"], checkout, env), "checkout-changed")
    public_head(command("public-head-after", query, workspace, env))
    return {"architecture": args.architecture, "commit": COMMIT, "tree": TREE, "version": VERSION,
            "package_sha256": ARCHIVE, "cache_sha256": CACHE, "verified_members_per_cli": len(expected),
            "local_catalogs": ["Claude", "Codex"], "forced_checkout_crlf": True, "prompts": 0}


def check_machine(path, machine):
    with path.open("rb") as stream:
        require(stream.read(2) == b"MZ", "pe-mz")
        stream.seek(0x3c)
        stream.seek(int.from_bytes(stream.read(4), "little"))
        require(stream.read(6) == b"PE\0\0" + machine.to_bytes(2, "little"), "pe-machine")


def check_native_host(machine):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.argtypes = []
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    pointer = ctypes.POINTER(ctypes.c_ushort)
    kernel.IsWow64Process2.argtypes = [ctypes.c_void_p, pointer, pointer]
    kernel.IsWow64Process2.restype = ctypes.c_int
    process, native = ctypes.c_ushort(), ctypes.c_ushort()
    require(kernel.IsWow64Process2(kernel.GetCurrentProcess(), ctypes.byref(process), ctypes.byref(native)),
            "native-host-query")
    require(process.value == 0 and native.value == machine, "native-host-architecture")


def prepare(architecture, scratch, env, *, fixture_ref=REF):
    python_platform, machine, target, codex_sha, claude_sha, branch, revision, tree = ASSETS[architecture]
    require(sysconfig.get_platform() == python_platform, "native-python-platform")
    check_native_host(machine)
    git = Path(env["SYSTEMROOT"]).parent / "Program Files" / "Git" / "cmd" / "git.exe"
    require(command("fixture-tree", [git, "rev-parse", f"{revision}^{{tree}}"], ROOT, env).strip()
            == tree.encode(), "fixture-tree-pin")
    for name in ("windows_standard_token.py", "windows_temporary_account.py"):
        relative = f"tests/{name}"
        source = command("fixture-blob", [git, "show", f"{revision}:{relative}"], ROOT, env)
        if name == "windows_temporary_account.py":
            old_ref = f"refs/heads/{branch}".encode()
            require(source.count(old_ref) == 1, "fixture-guard-pin")
            source = source.replace(old_ref, fixture_ref.encode())
            pack = b'        checkout / "direct-checkout" / ".git" / "objects" / "pack",'
            require(source.count(pack) == 1, "fixture-cleanup-pin")
            source = source.replace(pack, pack + b'\n        checkout / "claude" / "plugins" / "marketplaces"'
                                    b' / "claudexx-marketplace" / ".git" / "objects" / "pack",')
        with (ROOT / relative).open("xb") as file:
            file.write(source)

    archive = scratch / "codex.tar.gz"
    assets = scratch / "assets"
    assets.mkdir()
    claude = assets / "claude.exe"
    system = Path(env["SYSTEMROOT"]) / "System32"
    for url, path, digest in (
        (f"https://github.com/openai/codex/releases/download/rust-v0.178.0/codex-package-{target}.tar.gz",
         archive, codex_sha),
        (f"https://downloads.claude.ai/claude-code-releases/2.1.347/win32-{architecture}/claude.exe", claude, claude_sha),
    ):
        command("download", [system / "curl.exe", "--disable", "--proto", "=https", "--proto-redir", "=https",
                             "--fail", "--silent", "--show-error", "--location", "--max-time", "120",
                             "--output", path, url], ROOT, env, timeout=130)
        with path.open("rb") as stream:
            require(hashlib.file_digest(stream, "sha256").hexdigest() == digest, "download-sha")
    bins = assets / "codex"
    bins.mkdir()
    command("extract-codex", [system / "tar.exe", "-xzf", archive, "-C", bins], ROOT, env)
    codex, = bins.rglob("codex.exe")
    for path in (codex, claude):
        require(path.resolve(strict=True) == path, "binary-physical")
        check_machine(path, machine)
    return codex, claude


def launch(architecture):
    env = os.environ
    require(all(env.get(name) == value for name, value in {
        "GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": "alanperius/claudexx", "GITHUB_REPOSITORY_ID": "1496798655",
        "GITHUB_EVENT_NAME": "push", "GITHUB_REF": REF, "RUNNER_ENVIRONMENT": "github-hosted",
        "RUNNER_OS": "Windows", "RUNNER_ARCH": architecture.upper(),
    }.items()), "hosted-runner-scope")
    require(Path(env["GITHUB_WORKSPACE"]).resolve(strict=True) == ROOT == Path.cwd().resolve(strict=True),
            "hosted-checkout")
    git = Path(env["SYSTEMROOT"]).parent / "Program Files" / "Git" / "cmd" / "git.exe"
    require(command("diagnostic-revision", [git, "rev-parse", "HEAD"], ROOT, env).strip() == env["GITHUB_SHA"].encode(),
            "diagnostic-revision")
    require(command("diagnostic-base", [git, "rev-parse", f"{COMMIT}^{{commit}}", f"{COMMIT}^{{tree}}"],
                    ROOT, env).splitlines()
            == [COMMIT.encode(), TREE.encode()], "diagnostic-base")
    command("diagnostic-ancestry", [git, "merge-base", "--is-ancestor", COMMIT, "HEAD"], ROOT, env)
    command("diagnostic-product-parity", [git, "diff", "--exit-code", COMMIT, "HEAD", "--",
                                         ".gitattributes", ".agents", ".claude-plugin", "plugins/claudexx"], ROOT, env)
    with tempfile.TemporaryDirectory(prefix="cx-market-assets-", dir=env["RUNNER_TEMP"]) as temporary:
        scratch = Path(temporary).resolve(strict=True)
        product = scratch / "package.zip"
        command("build-package", [sys.executable, "-B", "tools/build_plugin.py", product], ROOT, env)
        package(product)
        codex, claude = prepare(architecture, scratch, env)
        assets = scratch / "assets"
        hashes = asset_hashes(assets)
        manifest = json.dumps(hashes, sort_keys=True).encode()
        canary = scratch / "owner-only-canary"
        canary.write_bytes(b"synthetic staging canary")
        require(canary.read_bytes() == b"synthetic staging canary", "creator-canary-read")
        from windows_temporary_account import fixture, guest_directories, require_hosted_fixture, run_on_desktop, temporary_account

        require_hosted_fixture()
        with temporary_account() as account, guest_directories(account[2]) as (root, guest):
            shutil.copyfile(product, root / "package.zip")
            copy = root / "assets"
            shutil.copytree(assets, copy, copy_function=shutil.copyfile)
            require(asset_hashes(copy) == hashes, "guest-staging-copy")
            (root / "assets.json").write_bytes(manifest)
            with fixture.fixture_desktop(account[2]) as desktop:
                report = root / "result.txt"
                args = ["--guest", "--report", str(report), "--architecture", architecture,
                        "--codex", str(copy / codex.relative_to(assets)), "--claude", str(copy / claude.relative_to(assets)),
                        "--canary", str(canary), "--assets-sha256", hashlib.sha256(manifest).hexdigest()]
                outcome = run_on_desktop(account, Path(__file__), args, guest, desktop, deadline_ms=420_000)
                if report.is_file() and report.stat().st_size <= 4096:
                    print(report.read_text(encoding="utf-8"), end="")
                require(outcome == 0 and report.is_file() and report.stat().st_size <= 4096, "guest-marketplace")
    print("Disposable Windows profiles and account cleaned.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--architecture", choices=tuple(ASSETS), required=True)
    parser.add_argument("--guest", action="store_true")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--claude", type=Path)
    parser.add_argument("--canary", type=Path)
    parser.add_argument("--assets-sha256")
    args = parser.parse_args()
    if not args.guest:
        launch(args.architecture)
        return
    require(all((args.report, args.codex, args.claude, args.canary, args.assets_sha256)), "guest-arguments")
    root = Path(os.environ["CLAUDEXX_HOSTED_FIXTURE_ROOT"]).resolve(strict=True)
    require(args.report == root / "result.txt" and Path(os.environ["CODEX_HOME"]) == root / "codex", "guest-root")
    with args.report.open("x", encoding="utf-8") as report, redirect_stdout(report):
        try:
            print(json.dumps(install(args, root), sort_keys=True))
        except RuntimeError as error:
            print(error)
            raise SystemExit(1) from None
        except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
            print(f"The marketplace check stopped ({type(error).__name__}).")
            raise SystemExit(1) from None


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as error:
        raise SystemExit(str(error)) from None
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit(f"The Windows fixture stopped ({type(error).__name__}).") from None
