"""Probe native marketplace updates without submitting any agent prompts."""
from contextlib import contextmanager
from functools import partial
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Thread
import zipfile

BASE = "370ded00c69735802074090a846a1a800219c2e9"
CANDIDATE = "339056d95409b9cc5b45125be5dcf6890c9bc865"
VERSIONS = {BASE: "0.3.0-beta.4", CANDIDATE: "0.3.0-beta.6"}
ZIP_SHA = {
    BASE: "ef832b4de89dad57c9c0ae8135ab0a1bb5f17e87edf82c0781f56ccc0b3a398c",
    CANDIDATE: "f9f5e8b85f33c8cd822718e428a0ea10e52c3ba5334e91c20f3d6c19e3cac824",
}
CLAUDE_PLUGIN = "claudexx@claudexx-marketplace"
CODEX_PLUGIN = "claudexx@claudexx-local"
GIT = "/usr/bin/git"


class QuietHTTP(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


@contextmanager
def serve(directory):
    handler = partial(QuietHTTP, directory=directory)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/catalog.git"
        finally:
            server.shutdown()
            worker.join(timeout=5)
            assert not worker.is_alive()


def probe(root, expected_codex_version):
    work = root / "work"
    assert not list(work.iterdir())
    home, codex_home, claude_home, bridge_home, temporary = (
        work / name for name in ("home", "codex", "claude", "bridge", "tmp")
    )
    for location in home, codex_home, claude_home, bridge_home, temporary:
        location.mkdir(mode=0o700)
    env = {
        "HOME": str(home), "PATH": f"{root / 'bin'}:/opt/homebrew/bin:/usr/bin:/bin",
        "TMPDIR": str(temporary), "CODEX_HOME": str(codex_home),
        "CLAUDE_CONFIG_DIR": str(claude_home), "CODEXP_HOME": str(bridge_home),
        "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": "http:file",
        "DISABLE_TELEMETRY": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }
    child_logs = work / "child-logs"
    child_logs.mkdir()
    counter = 0

    def command(label, *arguments, cwd=work, input_data=None):
        nonlocal counter
        counter += 1
        with (child_logs / f"{counter:02d}.log").open("xb") as log:
            result = subprocess.run(arguments, cwd=cwd, env=env,
                                    stdout=log, stderr=subprocess.STDOUT, timeout=100, **({"input": input_data} if input_data is not None else {"stdin": subprocess.DEVNULL}))
        if result.returncode:
            raise RuntimeError(f"{label} exited {result.returncode} (fixture log {counter:02d}).")
        return (child_logs / f"{counter:02d}.log").read_bytes()[-8192:]

    def claude(label, *args):
        return command(label, "claude", "plugin", *args)

    def codex(label, *args):
        return command(label, "codex", "plugin", *args)

    assert command("Codex version", "codex", "--version").strip() == f"codex-cli {expected_codex_version}".encode("ascii")
    assert command("Claude version", "claude", "--version").strip() == b"2.1.347 (Claude Code)"

    packages = {}
    for revision, filename in ((BASE, "baseline.zip"), (CANDIDATE, "target.zip")):
        path = root / filename
        assert sha256(path.read_bytes()).hexdigest() == ZIP_SHA[revision]
        with zipfile.ZipFile(path) as archive:
            assert not archive.testzip()
            packages[revision] = {name: archive.read(name) for name in archive.namelist()}

    sentinels = {
        bridge_home / "archive.fictional": b"synthetic archive",
        bridge_home / "binding.fictional": b"synthetic link",
        bridge_home / "checkpoint.fictional": b"synthetic checkpoint",
    }
    for path, contents in sentinels.items():
        path.write_bytes(contents)

    def unchanged():
        assert set(bridge_home.iterdir()) == set(sentinels)
        assert all(path.read_bytes() == contents for path, contents in sentinels.items())

    def cache(root, catalog, revision):
        return root / "plugins/cache" / catalog / "claudexx" / VERSIONS[revision]

    def read_cache(root, catalog, revision):
        root = cache(root, catalog, revision)
        expected = packages[revision]
        files = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
        assert files - {".in_use"} == set(expected), (catalog, sorted(files ^ set(expected)))
        for name, contents in expected.items():
            path = root / name
            assert not path.is_symlink() and path.read_bytes() == contents, (catalog, name)
        assert (root / "bin/codexp").stat().st_mode & 0o111

    def verified_status(revision, label):
        read_cache(codex_home, "claudexx-local", revision)
        read_cache(claude_home, "claudexx-marketplace", revision)
        version = VERSIONS[revision].encode("ascii")
        assert version in codex("Codex scoped list", "list", "--marketplace", "claudexx-local")
        assert version in claude("Claude list", "list")
        unchanged()
        print(f"{label}: {version.decode()}, {len(packages[revision])} matching files in both installed caches", flush=True)

    aliases = {"codex_alias": "fixture-codex", "claude_alias": "fixture-claude"}

    def check_aliases():
        config = json.loads(claude("Read Claude options", "configure", CLAUDE_PLUGIN, "--json"))
        assert all(config["inputs"][key] == value for key, value in aliases.items())

    repo = work / "verified-local-catalog"
    mirror = root / "http/catalog.git"
    with serve(root / "http") as url:
        command("Initial Claude Git clone", GIT, "clone", "--quiet", "--branch", "main", url, str(repo))
        assert command("Baseline Git ID", GIT, "rev-parse", "HEAD", cwd=repo).strip() == BASE.encode("ascii")
        codex("Codex marketplace add", "marketplace", "add", url, "--ref", "main")
        codex("Codex plugin add", "add", CODEX_PLUGIN)
        claude("Claude marketplace add", "marketplace", "add", str(repo))
        claude("Claude plugin install", "install", CLAUDE_PLUGIN)
        verified_status(BASE, "Clean install")
        command("Save synthetic Claude options", "claude", "plugin", "configure", CLAUDE_PLUGIN,
                "--values-stdin", input_data=json.dumps(aliases).encode("ascii"))
        check_aliases()

        command("Move fixture main forward", GIT, "-C", str(mirror), "update-ref", "refs/heads/main", CANDIDATE, BASE)
        command("Refresh loopback Git metadata", GIT, "-C", str(mirror), "update-server-info", "--force")
        command("Refresh the local Claude Git catalog", GIT, "-C", str(repo), "pull", "--quiet", "--ff-only")
        assert command("Candidate Git ID", GIT, "rev-parse", "HEAD", cwd=repo).strip() == CANDIDATE.encode("ascii")
        codex("Codex marketplace upgrade", "marketplace", "upgrade", "claudexx-local")
        claude("Claude marketplace update", "marketplace", "update", "claudexx-marketplace")
        claude("Claude plugin update", "update", CLAUDE_PLUGIN)
        verified_status(CANDIDATE, "Upgrade")
        check_aliases()

        inline = command("Claude session-only older plugin", "claude", "--plugin-dir", str(root / "baseline.zip"),
                         "plugin", "list")
        assert b"claudexx@inline" in inline and VERSIONS[BASE].encode("ascii") in inline
        verified_status(CANDIDATE, "Installed version after session-only Claude rollback")
        check_aliases()

        codex("Codex remove", "remove", CODEX_PLUGIN)
        codex("Codex marketplace remove", "marketplace", "remove", "claudexx-local")
        codex("Codex marketplace add tag", "marketplace", "add", url, "--ref", "v0.3.0-beta.4")
        codex("Codex previous plugin add", "add", CODEX_PLUGIN)
        command("Switch verified Claude local checkout to baseline", GIT, "-C", str(repo), "checkout",
                "--quiet", "--detach", BASE)
        claude("Refresh baseline Claude local catalog", "marketplace", "update", "claudexx-marketplace")
        claude("Install previous Claude version through update", "update", CLAUDE_PLUGIN)
        verified_status(BASE, "Persistent rollback")
        check_aliases()
        codex("Codex uninstall", "remove", CODEX_PLUGIN)
        claude("Claude uninstall", "uninstall", CLAUDE_PLUGIN)
        assert b"claudexx@" not in claude("Claude list after uninstall", "list")
        after_removal = codex("Codex list after uninstall", "list", "--marketplace", "claudexx-local", "--json")
        assert json.loads(after_removal)["installed"] == []
        unchanged()
        print("Uninstall: both installations absent; synthetic bridge files unchanged.", flush=True)

        codex("Remove old Codex catalog registration", "marketplace", "remove", "claudexx-local")
        codex("Restore Codex main catalog registration", "marketplace", "add", url, "--ref", "main")
        codex("Reinstall Codex stable channel plugin", "add", CODEX_PLUGIN)
        command("Restore main for the Claude local catalog", GIT, "-C", str(repo), "checkout",
                "--quiet", "main")
        claude("Refresh main Claude local catalog", "marketplace", "update", "claudexx-marketplace")
        claude("Reinstall current Claude plugin", "install", CLAUDE_PLUGIN)
        verified_status(CANDIDATE, "Reinstall")
        print("Synthetic alias options survived update and rollback. Zero prompts.", flush=True)



if __name__ == "__main__":
    os.umask(0o077)
    root = Path(sys.argv[1]).resolve(strict=True)
    assert root.name.startswith("clx-market.")
    if sys.platform == "linux":
        assert root.parent == Path("/fixture")
        assert os.getuid() == os.geteuid() == 1000
        assert {entry.name for entry in Path("/sys/class/net").iterdir()} == {"lo"}
    else:
        assert sys.platform == "darwin" and root.parent == Path("/private/tmp")
    probe(root, sys.argv[2])
