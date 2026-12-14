import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import shutil
import subprocess
import unittest
from unittest.mock import patch

import install


class InstallerTest(unittest.TestCase):
    def test_preserves_settings_and_can_be_reversed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            profile = root / "isolated"
            (profile / "projects").mkdir(parents=True)
            workspace = root / "work"
            workspace.mkdir()
            state = root / "state"
            commands = root / "commands"
            source = b'{"theme":"fictional","hooks":{"SessionStart":[]}}\n'
            settings = profile / "settings.json"
            settings.write_bytes(source)
            args = ["--profile-dir", str(profile), "--workspace", str(workspace), "--bin-dir", str(commands)]
            with (patch.dict(os.environ, {}, clear=True),
                  patch.object(install.platform_paths, "default_state", return_value=state),
                  contextlib.redirect_stdout(io.StringIO())):
                self.assertEqual(install.main(["install", *args, "--with-return"]), 0)
                version = subprocess.check_output([(commands / "codexp"), "--version"], text=True).strip()
                self.assertEqual(version, (install.SOURCE / "codexp_cli" / "VERSION").read_text().strip())
                data = json.loads(settings.read_text())
                self.assertEqual(data["hooks"]["SessionStart"], [])
                self.assertIn("_return-hook", data["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"])
                self.assertIn("_return-stop", data["hooks"]["Stop"][0]["hooks"][0]["command"])
                self.assertEqual(data["hooks"]["UserPromptExpansion"][0]["matcher"], "to-codex")
                self.assertEqual(install.main(["install", *args, "--with-return"]), 0)
                self.assertEqual(install.main(["uninstall", *args]), 0)
                self.assertEqual(json.loads(settings.read_bytes()), json.loads(source))
                self.assertEqual(install.main(["install", *args, "--with-return"]), 0)
                stored = json.loads(settings.read_text())
                stored["addedAfterSetup"] = True
                settings.write_text(json.dumps(stored))
                self.assertEqual(install.main(["uninstall", *args]), 0)
            self.assertTrue(json.loads(settings.read_text())["addedAfterSetup"])
            backups = list((state / "backups").glob("*/settings.json"))
            self.assertFalse(backups)
            self.assertFalse((commands / "codexp").exists())

    def test_upgrade_rollback_and_independent_archive(self):
        with tempfile.TemporaryDirectory(prefix="codexp-install with spaces-") as tmp:
            root = Path(tmp).resolve()
            profile, state, commands, work = (root / part for part in
                                              ("isolated profile", "state", "bin path", "test workspace"))
            (profile / "projects").mkdir(parents=True)
            work.mkdir()
            args = ["--profile-dir", str(profile), "--workspace", str(work), "--bin-dir", str(commands)]
            with (patch.dict(os.environ, {}, clear=True),
                  patch.object(install.platform_paths, "default_state", return_value=state),
                  contextlib.redirect_stdout(io.StringIO())):
                self.assertEqual(install.main(["install", *args, "--with-return"]), 0)
                package, settings = state / "codexp.pyz", profile / "settings.json"
                before, original = package.read_bytes(), settings.read_bytes()
                archive_marker = state / "synthetic-history.txt"
                archive_marker.write_text("fixture archive state")
                candidate = root / "distribution candidate"
                candidate.mkdir()
                shutil.copyfile(install.SOURCE / "LICENSE", candidate / "LICENSE")
                shutil.copytree(install.SOURCE / "codexp_cli", candidate / "codexp_cli")
                shutil.copytree(install.SOURCE / "skills", candidate / "skills")
                (candidate / "codexp_cli" / "VERSION").write_text("0.2.0-fictional-update\n")
                with patch.object(install, "SOURCE", candidate):
                    self.assertEqual(install.main(["update", *args]), 0)
                    self.assertEqual(install.main(["update", *args]), 0)
                    updated = subprocess.check_output([(commands / "codexp"), "--version"], text=True).strip()
                    self.assertEqual(updated, "0.2.0-fictional-update")
                self.assertEqual(install.main(["rollback", *args]), 0)
                self.assertEqual(package.read_bytes(), before)
                restored = subprocess.check_output([(commands / "codexp"), "--version"], text=True).strip()
                self.assertEqual(restored, (install.SOURCE / "codexp_cli" / "VERSION").read_text().strip())
                self.assertEqual(settings.read_bytes(), original)
                self.assertEqual(archive_marker.read_text(), "fixture archive state")

    def test_forbidden_default_lexical_path_is_rejected(self):
        with self.assertRaises(install.history.TransferError):
            install.history.require_profile(Path.home() / ".claude")
