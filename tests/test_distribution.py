"""Regression coverage for release inventories, privacy notice and legacy receipts."""

import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import install
from codexp_cli import bridge, codexp, history, package_files
from codexp_cli.progress import Progress
from tools import build_plugin


class Distribution(unittest.TestCase):
    def test_builds_physical_inventory_and_excludes_other_files(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name).resolve()
            package = folder / "plugin"
            for rel in package_files.PLUGIN:
                item = package / rel
                item.parent.mkdir(parents=True, exist_ok=True)
                item.write_bytes(package_files.read_member(build_plugin.PACKAGE, rel))
            for name in (".env", "codexp_cli/private_sample.py", "sample.return.json"):
                (package / name).write_text("fictional private file")
            archive = folder / "plugin.zip"
            with patch.object(build_plugin, "PACKAGE", package):
                build_plugin.build(archive)
                for rel in package_files.PLUGIN:
                    (package / rel).chmod(0o700 if rel == Path("bin/codexp") else 0o600)
                rebuild = folder / "plugin-rebuilt.zip"
                build_plugin.build(rebuild)
            self.assertEqual(archive.read_bytes(), rebuild.read_bytes())
            with zipfile.ZipFile(archive) as output:
                self.assertEqual(set(output.namelist()), {p.as_posix() for p in package_files.PLUGIN})
                self.assertIsNone(output.testzip())
                for info in output.infolist():
                    mode = 0o100755 if info.filename == "bin/codexp" else 0o100644
                    self.assertEqual(info.external_attr >> 16, mode)
            with patch.object(install, "SOURCE", package), zipfile.ZipFile(io.BytesIO(install.bundle())) as output:
                self.assertEqual(set(output.namelist()), {"__main__.py", *(p.as_posix() for p in package_files.BACKEND)})

    def test_git_ignore_excludes_local_state_and_keeps_fixture_source(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            subprocess.run(["git", "init", "-q", name], check=True)
            folder.joinpath(".gitignore").write_bytes((build_plugin.ROOT / ".gitignore").read_bytes())
            private = ["settings.local.json", "auth.json", ".ai/HANDOFF.md", "demo.return.json", ".env",
                       "history.sqlite3-wal", "ACTIVE.json", "trace.log", "example.pem", "candidate.zip"]
            result = subprocess.run(["git", "check-ignore", "--stdin"], cwd=folder, text=True, check=True,
                                    input="\n".join([*private, "tests/test_history.py"]) + "\n", capture_output=True)
            self.assertEqual(result.stdout.splitlines(), private)

    def test_notice_is_shown_once(self):
        with tempfile.TemporaryDirectory() as name:
            output = io.StringIO()
            progress = Progress(stream=output, quiet=True)
            with patch.object(history, "ROOT", Path(name)):
                codexp.announce_privacy(progress)
                codexp.announce_privacy(progress)
            self.assertEqual(output.getvalue().count("Privacy:"), 1)

    def test_streamed_digest_matches_existing_receipts(self):
        evidence = [{"text": "é" * 8000, "records": list(range(25))}]
        canonical = json.dumps(evidence, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
        self.assertEqual(bridge.stable_digest(evidence), hashlib.sha256(canonical.encode()).hexdigest())
