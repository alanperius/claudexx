"""Attest both active catalogs and select hooks from the installed Claude package."""
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess

from observer import attest

ORDER = ("0.3.0-beta.6", "1.0.0-rc.1") * 2
ACTIONS = {"_mod-command": "push", "_mod-return": "pull", "_plugin-return-hook": "receipt-hook",
           "_plugin-return-stop": "stop-hook"}


def private(folder):
    st = folder.lstat()
    assert folder.resolve(strict=True) == folder and stat.S_ISDIR(st.st_mode)
    assert st.st_uid == os.getuid() and stat.S_IMODE(st.st_mode) == 0o700


def unique(items):
    result = dict(items)
    assert len(result) == len(items)
    return result


class Catalog:
    def __init__(self, root, env, cwd):
        self.root = root
        self.env = {**env, "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1",
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0"}
        self.cwd = cwd
        self.source = root / "Claudexx local fixture"
        self.phase = -1
        self.profile = Path(env["CLAUDE_CONFIG_DIR"])
        self.home = Path(env["CODEX_HOME"])
        assert self.profile == root / "isolated claude fixture" and self.home == root / "codex-state"
        self.settings = self.profile / "settings.json"
        with self.settings.open("x") as stream:
            json.dump({"env": {"CLAUDEXX_MARKETPLACE_SMOKE_SENTINEL": "keep"},
                       "syncClaudeAiPlugins": False, "syncClaudeAiSkills": False}, stream)
        self.paths = ((Path("/native-codex/bin/codex"), "claudexx-local", self.home),
                      (Path("/native-claude/claude"), "claudexx-marketplace", self.profile))

    def command(self, binary, *args):
        data = subprocess.run([binary, "plugin", *args], cwd=self.cwd, env=self.env,
                              stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=30)
        assert len(data.stdout) <= 65536
        return data.stdout

    def change(self, tree):
        self.phase += 1
        version = ORDER[self.phase]
        assert tree == Path("/repo" if self.phase % 2 else "/beta6")
        private(self.root)
        if self.phase:
            self.inventory(ORDER[self.phase - 1])
            retired = self.root / ("retired-" + str(self.phase))
            assert not os.path.lexists(retired)
            self.source.rename(retired)
        self.source.mkdir(mode=0o700)
        for part in (".agents", ".claude-plugin", "plugins/claudexx"):
            shutil.copytree(tree / part, self.source / part)
        attest(self.source / "plugins/claudexx", version)
        for binary, name, home in self.paths:
            identifier = "claudexx@" + name
            if self.phase == 0:
                self.command(binary, "marketplace", "add", str(self.source))
                self.command(binary, "add" if home == self.home else "install", identifier)
            elif home == self.home:
                self.command(binary, "remove", identifier)
                self.command(binary, "add", identifier)
            else:
                self.command(binary, "marketplace", "update", name)
                self.command(binary, "update", identifier)
        return Route(self)

    def inventory(self, version):
        private(self.source)
        validators = []
        settings = json.loads(self.settings.read_bytes(), object_pairs_hook=unique)
        assert settings["env"]["CLAUDEXX_MARKETPLACE_SMOKE_SENTINEL"] == "keep"
        attest(self.source / "plugins/claudexx", version)
        for _, name, home in self.paths:
            cached = home / "plugins/cache" / name / "claudexx" / version
            attest(cached, version)
            for path in (cached, cached / "bin/codexp", cached / "bin/codexp.py"):
                st = path.lstat()
                assert st.st_uid == os.geteuid()
                assert stat.S_ISDIR(st.st_mode) if path == cached else stat.S_ISREG(st.st_mode) and st.st_nlink == 1
                validators.append((st.st_dev, st.st_ino))
        return validators

    def listing(self, version):
        assert version == ORDER[self.phase]
        for binary, name, home in self.paths:
            identifier = "claudexx@" + name
            if home == self.home:
                raw = self.command(binary, "list", "--json", "--marketplace", name)
                data = json.loads(raw, object_pairs_hook=unique)
                row, = [item for item in data["installed"] if item["pluginId"] == identifier]
                source = row["marketplaceSource"]
                assert row["installed"] is True and row["enabled"] is True and source["sourceType"] == "local"
                origin = Path(source["source"])
            else:
                data = json.loads(self.command(binary, "list", "--json"), object_pairs_hook=unique)
                row, = [item for item in data if item.get("id", item.get("name")) == identifier]
                settings = json.loads(self.settings.read_bytes(), object_pairs_hook=unique)
                assert row.get("enabled") is True or settings["enabledPlugins"][identifier] is True
                meta = json.loads((home / "plugins/known_marketplaces.json").read_bytes(),
                                  object_pairs_hook=unique)[name]
                origin = Path(meta["source"].get("path", meta.get("installLocation")))
                assert Path(row["installPath"]).resolve(strict=True) == self.profile / "plugins/cache" / name / "claudexx" / version
            assert row["version"] == version and origin.resolve(strict=True) == self.source


class Route:
    def __init__(self, catalog):
        self.catalog = catalog
        self.version = ORDER[catalog.phase]
        self.executable = catalog.profile / "plugins/cache/claudexx-marketplace/claudexx" / self.version / "bin/codexp"
        self.fingerprint = catalog.inventory(self.version)
        self.actions = []
        self.listings = 0

    def check(self, home, executable):
        assert home == self.catalog.home and self.executable == executable
        assert self.version == ORDER[self.catalog.phase]
        assert self.catalog.inventory(self.version) == self.fingerprint

    def listing(self):
        self.catalog.listing(self.version)
        self.check(self.catalog.home, self.executable)
        self.listings += 1

    def label(self, home, command):
        self.check(home, command[0])
        assert self.listings == 1 and len(command) == 2
        self.actions.append(ACTIONS[command[1]])
