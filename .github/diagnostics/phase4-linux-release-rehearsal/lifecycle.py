"""Use one offline catalog checkout and preserve a synthetic binding across versions."""

import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import uuid
import zipfile

ROOT = Path("/fixture/market")
CATALOG = ROOT / "catalog"
CHECKOUTS = {
    "beta4": ("370ded00c69735802074090a846a1a800219c2e9", "cd284a237fdacee9b870c9030bbf0a8f45eec689"),
    "beta6": ("a28b0dc6df8b4802779e149eaf5a86dd8348bad5", "b6b417a9998f022203793be74be88b46793cc344"),
    "rc": ("7b2c53179ce954c3817fdbc8a8f681a8d660faec", "d26f43ccb5030b1d02dadf09a8b49fad691c30b9"),
    "stable": ("7e90377f0840c69ec384596844b698adbc439dfd", "875167a47432ac4dee5f6a032eeaa275b37dcdaf"),
}
IDENTITY = {"source": str(uuid.UUID(int=7001)), "thread": str(uuid.UUID(int=7002))}
PINS = {
    "beta4": ("0.3.0-beta.4", "ef832b4de89dad57c9c0ae8135ab0a1bb5f17e87edf82c0781f56ccc0b3a398c"),
    "beta6": ("0.3.0-beta.6", "18fe885ddfec28c526f084ab3a4bbbac7cdfd0f1c88b6e983dd0410bb0a95a59"),
    "rc": ("1.0.0-rc.1", "8811c400f4bc057d2cae8bf89a8b99b2bb3a3964fb83e6c35813c9f643f2faad"),
    "stable": ("1.0.0", "2ae8f1f45a955e771ee93ae51286177e5723e5f373cf9ee3d1f4f152d1c5756c"),
}
MARKER = ".orphaned_at"
PHASES = (("beta4", (3,)), ("beta6", (4, 5)), ("rc", (6,)),
          ("stable", (7, 8)), ("rc", (9,)), ("stable", (10, 11)))


def require(condition, label):
    if not condition:
        raise AssertionError(label)


def inventory(root):
    require(root.resolve(strict=True) == root and root.is_dir(), "inventory-root")
    files = {}
    for path in root.rglob("*"):
        require(not path.is_symlink(), "inventory-link")
        if path.is_file():
            files[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def package_files(name):
    version, digest = PINS[name]
    archive = ROOT / f"{name}.zip"
    require(hashlib.sha256(archive.read_bytes()).hexdigest() == digest, "archive-digest")
    with zipfile.ZipFile(archive) as package:
        require(package.read("codexp_cli/VERSION").decode().strip() == version, "archive-version")
        for manifest in (".claude-plugin/plugin.json", ".codex-plugin/plugin.json"):
            require(json.loads(package.read(manifest))["version"] == version, "archive-manifest-version")
        members = package.namelist()
        require(len(members) == len(set(members)) == (28 if name == "beta4" else 32), "archive-inventory")
        return {member.filename: (hashlib.sha256(package.read(member)).hexdigest(),
                                  stat.S_IMODE(member.external_attr >> 16))
                for member in package.infolist()}


def verify_members(root, expected, *, cached=False):
    observed = inventory(root)
    extras = set(observed) - set(expected)
    require(extras <= ({MARKER} if cached else set()), "unexpected-package-member")
    for name, (digest, expected_mode) in expected.items():
        require(observed.get(name) == digest, "package-member-digest")
        observed_mode = stat.S_IMODE((root / name).stat().st_mode)
        # Umask may remove group and world permissions. Owner access must match.
        require((observed_mode & 0o700) == (expected_mode & 0o700) and not observed_mode & ~expected_mode,
                "package-member-mode")
    return MARKER in extras


def change_checkout(name, env, packages):
    commit, tree = CHECKOUTS[name]
    git = ["/usr/bin/git", "-c", "core.hooksPath=/dev/null", "-c", "core.autocrlf=false"]
    require(CATALOG.resolve(strict=True) == CATALOG and (CATALOG / ".git").is_dir(), "catalog-root")
    require(not run(git + ["remote"], env, CATALOG, "catalog-remotes"), "catalog-remote-present")
    require(not run(git + ["tag", "--list"], env, CATALOG, "catalog-tags"), "catalog-tag-present")
    run(git + ["checkout", "--quiet", "--detach", commit], env, CATALOG, "catalog-checkout")
    require(run(git + ["rev-parse", "HEAD", "HEAD^{tree}"], env, CATALOG, "catalog-git-pins").decode().splitlines()
            == [commit, tree], "catalog-source-pins")
    require(not run(git + ["status", "--porcelain"], env, CATALOG, "catalog-clean"), "catalog-dirty")
    verify_members(CATALOG / "plugins/claudexx", packages[name])


def run(argv, env, cwd, label):
    # CLI output remains in this private fixture and is never echoed on errors.
    with tempfile.TemporaryFile(dir=cwd) as output, tempfile.TemporaryFile(dir=cwd) as diagnostic:
        result = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=output, stderr=diagnostic, timeout=30)
        require(result.returncode == 0, f"{label}-exit")
        output.seek(0)
        data = output.read(65_537)
    require(len(data) <= 65_536, f"{label}-output-size")
    return data


class Vendor:
    def __init__(self, kind, workspace, env):
        self.kind = kind
        self.workspace = workspace
        self.env = env
        self.codex = kind == "codex"
        self.catalog = "claudexx-local" if self.codex else "claudexx-marketplace"
        self.id = f"claudexx@{self.catalog}"
        self.home = Path(env["CODEX_HOME" if self.codex else "CLAUDE_CONFIG_DIR"])
        self.cache = self.home / "plugins/cache" / self.catalog / "claudexx"
        self.binary = Path("/native-codex/bin/codex" if self.codex else "/native-claude/claude")

    def plugin(self, *args):
        return run([self.binary, "plugin", *args], self.env, self.workspace, f"{self.kind}-{'-'.join(args[:2])}")

    def activate(self, *, change_version):
        if not change_version:
            self.plugin("marketplace", "add", str(CATALOG))
            self.plugin("add" if self.codex else "install", self.id)
        elif self.codex:
            self.plugin("remove", self.id)
            self.plugin("add", self.id)
        else:
            self.plugin("marketplace", "update", self.catalog)
            self.plugin("update", self.id)

    def verify_active(self, name, packages):
        wanted = packages[name]
        version = PINS[name][0]
        if self.codex:
            listing = json.loads(self.plugin("list", "--json", "--marketplace", self.catalog))
            entry, = [row for row in listing["installed"] if row["pluginId"] == self.id]
            source = entry["marketplaceSource"]
            require(entry["installed"] and entry["enabled"] and source["sourceType"] == "local",
                    "codex-active-plugin")
            source_path = Path(source["source"])
        else:
            listing = json.loads(self.plugin("list", "--json"))
            entry, = [row for row in listing if row.get("id", row.get("name")) == self.id]
            settings = json.loads((self.home / "settings.json").read_text())
            require(entry.get("enabled") is True or settings["enabledPlugins"][self.id] is True,
                    "claude-active-plugin")
            metadata = json.loads((self.home / "plugins/known_marketplaces.json").read_text())[self.catalog]
            source_path = Path(metadata["source"].get("path", metadata.get("installLocation")))
            require(Path(entry["installPath"]).samefile(self.cache / version), "claude-active-cache")
        require(entry["version"] == version and source_path.samefile(CATALOG), "active-version-and-source")
        package = self.cache / version
        orphaned = verify_members(package, wanted, cached=True)
        retired = {}
        for label, (old_version, _) in PINS.items():
            if label == name:
                continue
            prior = self.cache / old_version
            require(not prior.is_symlink(), "retired-cache-link")
            if not prior.exists():
                retired[old_version] = "not-present"
                continue
            files = inventory(prior)
            matching = sum(files.get(key) == digest for key, (digest, _) in packages[label].items())
            retired[old_version] = {"orphan_marker": MARKER in files, "matching_members": matching,
                                    "observed_files": len(files)}
        return package, {"version": version, "members": len(wanted), "active_orphan_marker": orphaned,
                         "retired": retired}


def recorded_evidence(limit):
    return [{"turn": f"turn-{number}", "item": "local-fixture", "kind": "agentMessage",
             "text": f"Fictitious revision {number}. " + ("larger synthetic record. " * (125 if number == 4 else 3))}
            for number in range(1, limit + 1)]


def worker():
    from importlib import import_module

    cache = Path(sys.argv[2]).resolve(strict=True)
    job = json.loads(sys.argv[3])
    require(type(job["phase"]) is int and 0 <= job["phase"] < len(PHASES), "phase-range")
    sys.path.insert(0, str(cache))
    module = import_module("codexp_cli.bridge")
    require(Path(module.__file__).resolve(strict=True) == cache / "codexp_cli/bridge.py", "wrong-python-import")
    require(Path(module.h.__file__).resolve(strict=True) == cache / "codexp_cli/history.py",
            "wrong-filesystem-import")
    archive = ROOT / "receipt-fixture"
    binding = archive / "binding.json"
    initial = {"uuid": IDENTITY["source"], "thread_id": IDENTITY["thread"]}
    state = json.loads(binding.read_bytes()) if binding.exists() else initial
    require(all(state[key] == value for key, value in initial.items()), "binding-identity")
    require("return_checkpoint" not in state, "checkpoint-before-final-ack")
    expected = job["earlier"]
    before_reads = inventory(archive)
    previous_deltas = {name: checksum for name, checksum in before_reads.items() if name.endswith(".return-delta.json")}
    for row in expected:
        value = module.archived_packet(archive, IDENTITY["source"], row["receipt"])
        require(value["thread"] == IDENTITY["thread"] and value["checksum"] == row["checksum"] and
                value["records"] == recorded_evidence(row["count"]), "archived-receipt-changed")
        raw_delta = json.loads((archive / f"{row['receipt']}.return-delta.json").read_bytes())
        require(raw_delta["base"] == row["base"] and "archive_root_count" not in raw_delta,
                "archived-delta-metadata-changed")
        require(value["verified_projects"] == [], "archived-project-metadata")
    require(inventory(archive) == before_reads, "archive-reads-mutated-state")

    published = []
    for count in job.get("publish", []):
        records = recorded_evidence(count)
        anchor = {"id": records[-1]["turn"], "digest": module.stable_digest(records[-1:])}
        with module.h.locked(archive):
            packet = module.prepare(archive, state, binding, records, (anchor, []), [], push=True)
        receipt = packet["receipt"]
        delta = json.loads((archive / f"{receipt}.return-delta.json").read_bytes())
        previous = (published or expected)[-1]["receipt"] if published or expected else None
        require(delta["base"] == previous and "archive_root_count" not in delta, "unexpected-chain-layout")
        require(module.archived_packet(archive, IDENTITY["source"], receipt) == packet, "written-receipt-verification")
        require(packet["records"] == records and state["next_prompt_receipt"] == state["resume_receipt"] == receipt and
                "return_checkpoint" not in state, "unexpected-transfer-checkpoint")
        require(packet["verified_projects"] == [], "new-project-metadata")
        published.append({"receipt": receipt, "count": count, "checksum": packet["checksum"],
                          "base": delta["base"]})
    if job.get("acknowledge"):
        with module.h.locked(archive):
            value = module.pending_packet(archive, state)
            require(module.acknowledge(state, binding, value) and
                    state["return_checkpoint"]["last_receipt"] == expected[-1]["receipt"] and
                    not any(key in state for key in ("return_pending", "next_prompt_receipt", "resume_receipt")),
                    "explicit-final-ack")
    after = inventory(archive)
    require(all(after.get(name) == checksum for name, checksum in previous_deltas.items()),
            "historical-delta-bytes-changed")
    return {"read": len(expected), "published": published, "acknowledged": bool(job.get("acknowledge"))}


def main():
    packages = {name: package_files(name) for name in PINS}
    profiles = ROOT / "profiles"
    profiles.mkdir(mode=0o700)
    paths = {name: profiles / name for name in ("home", "claude", "codex", "workspace", "temp")}
    for path in paths.values():
        path.mkdir(mode=0o700)
    bridge_dir = ROOT / "receipt-fixture"
    bridge_dir.mkdir(mode=0o700)
    env = {"HOME": str(paths["home"]), "CLAUDE_CONFIG_DIR": str(paths["claude"]),
           "CODEX_HOME": str(paths["codex"]), "TMPDIR": str(paths["temp"]), "PATH": "/usr/bin:/bin",
           "PYTHONNOUSERSITE": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
           "DISABLE_AUTOUPDATER": "1", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_ALLOW_PROTOCOL": "file"}
    (paths["codex"] / "config.toml").write_text('cli_auth_credentials_store = "file"\nhide_agent_reasoning = true\n')
    (paths["claude"] / "settings.json").write_text(json.dumps({"env": {"CLAUDEXX_MARKETPLACE_SMOKE_SENTINEL": "keep"},
                                                             "syncClaudeAiPlugins": False, "syncClaudeAiSkills": False}))
    vendors = [Vendor(kind, paths["workspace"], env) for kind in ("codex", "claude")]
    cli_versions = (b"codex-cli 0.178.0", b"2.1.347 (Claude Code)")
    for vendor, expected_version in zip(vendors, cli_versions, strict=True):
        require(run([vendor.binary, "--version"], env, vendor.workspace, "cli-version").strip() == expected_version,
                "unexpected-cli-version")
    print(json.dumps({"codex_version": "0.178.0", "claude_version": "2.1.347"}), flush=True)
    installed = []
    ledger = []
    script = Path(__file__).resolve()
    for phase, (kind, sizes) in enumerate(PHASES):
        print(json.dumps({"begin_phase": phase + 1, "snapshot": kind}), flush=True)
        before = inventory(bridge_dir)
        change_checkout(kind, env, packages)
        listing = {}
        installed.clear()
        for vendor in vendors:
            vendor.activate(change_version=phase > 0)
            path, evidence = vendor.verify_active(kind, packages)
            installed.append(path)
            listing[vendor.kind] = evidence
        require(inventory(bridge_dir) == before, "vendor-commands-changed-receipts")
        require(b'hide_agent_reasoning = true' in (paths["codex"] / "config.toml").read_bytes(),
                "codex-settings-not-preserved")
        require(json.loads((paths["claude"] / "settings.json").read_text())["env"]["CLAUDEXX_MARKETPLACE_SMOKE_SENTINEL"] == "keep",
                "claude-settings-not-preserved")
        writer = installed[phase % 2]
        reader = installed[(phase + 1) % 2]
        result = json.loads(run([sys.executable, "-I", "-B", script, "--worker", writer,
                                 json.dumps({"earlier": ledger, "publish": sizes, "phase": phase})], env, paths["workspace"], "writer"))
        require(result["read"] == len(ledger), "writer-read-count")
        ledger += result["published"]
        result = json.loads(run([sys.executable, "-I", "-B", script, "--worker", reader,
                                 json.dumps({"earlier": ledger, "phase": phase, "acknowledge": phase == len(PHASES) - 1})],
                                env, paths["workspace"], "reader"))
        require(result["read"] == len(ledger), "reader-read-count")
        if phase == 4:
            require(ledger[-1]["base"] == ledger[-2]["receipt"],
                    "rollback-did-not-append")
        if phase == len(PHASES) - 1:
            require(result["acknowledged"], "final-ack-missing")
        print(json.dumps({"phase": phase + 1, "writer": vendors[phase % 2].kind, "vendors": listing,
                          "verified_receipts": len(ledger), "records_before_ack": sizes[-1],
                          "acknowledged": result["acknowledged"]}), flush=True)


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "--worker":
            print(json.dumps(worker()))
        else:
            main()
    except Exception as error:
        # Labels above describe fixture operations. Never echo native output or file paths.
        label = str(error)
        if isinstance(error, AssertionError) and label.isascii() and label.replace("-", "").isalnum() and len(label) <= 80:
            print("Failure:", label, file=sys.stderr)
        else:
            print("Failure class:", type(error).__name__, file=sys.stderr)
        raise SystemExit(1) from None
