"""Regression coverage for release inventories, privacy notice and legacy receipts."""

import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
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

    def test_release_archive_requires_exact_commit_version_bytes_and_checksum(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name).resolve()
            source = folder / "release source"
            source.mkdir()
            paths = [Path("LICENSE"), Path(".agents/plugins/marketplace.json"), Path(".claude-plugin/marketplace.json"),
                     Path("tools/build_plugin.py"), Path("tools/check_distribution.py"),
                     *(Path("plugins/claudexx") / item for item in package_files.PLUGIN)]
            for relative in paths:
                destination = source / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(package_files.read_member(build_plugin.ROOT, relative))
            git_env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
            subprocess.run(["git", "init", "-q"], cwd=source, env=git_env, check=True)
            subprocess.run(["git", "-c", "core.autocrlf=false", "add", "--", "."], cwd=source, env=git_env, check=True)
            launcher = "plugins/claudexx/bin/codexp"
            subprocess.run(["git", "update-index", "--chmod=+x", "--", launcher],
                           cwd=source, env=git_env, check=True)
            subprocess.run(["git", "-c", "user.name=Claudexx Fixture", "-c", "user.email=fixture@example.invalid",
                            "commit", "-qm", "Synthetic release source"], cwd=source, env=git_env, check=True)
            commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, env=git_env, text=True).strip()
            tag = "v" + (source / "plugins/claudexx/codexp_cli/VERSION").read_text().strip()
            archive = folder / f"claudexx-{tag}.zip"
            checksum = folder / "SHA256SUMS"
            subprocess.run([sys.executable, "-B", "tools/build_plugin.py", str(archive)], cwd=source, check=True)
            canonical = archive.read_bytes()
            digest = hashlib.sha256(canonical).hexdigest()
            command = [sys.executable, "-B", "tools/check_distribution.py", "--archive", str(archive),
                       "--sha256sums", str(checksum)]

            def verify(revision, version, *options):
                return subprocess.run([*command, "--commit", revision, "--release-tag", version, *options],
                                      cwd=source, env=git_env, capture_output=True, text=True, timeout=30)

            checksum.write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
            verified = verify(commit, tag)
            self.assertEqual(verified.returncode, 0, verified.stderr)
            self.assertIn(digest, verified.stdout)
            for revision, version, detail in (("0" * 40, tag, "exact reviewed commit"),
                                               (commit, "v0.0.0", "committed package version")):
                with self.subTest(detail=detail):
                    result = verify(revision, version)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(detail, result.stderr)
            checksum.write_text(f"{digest}  ../{archive.name}\n", encoding="utf-8")
            result = verify(commit, tag)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("one entry naming the supplied ZIP", result.stderr)
            checksum.write_text(f"{'0' * 64}  {archive.name}\n", encoding="utf-8")
            result = verify(commit, tag)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("does not match SHA256SUMS", result.stderr)
            corrupt = canonical[:-1] + bytes([canonical[-1] ^ 1])
            archive.write_bytes(corrupt)
            checksum.write_text(f"{hashlib.sha256(corrupt).hexdigest()}  {archive.name}\n", encoding="utf-8")
            result = verify(commit, tag)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("bytes differ from the rebuilt package", result.stderr)

            archive.write_bytes(canonical)
            checksum.write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
            missing_tag = verify(commit, tag, "--require-tag")
            self.assertNotEqual(missing_tag.returncode, 0)
            self.assertIn("fetched release tag must resolve", missing_tag.stderr)
            subprocess.run(["git", "-c", "user.name=Claudexx Fixture", "-c", "user.email=fixture@example.invalid",
                            "tag", "-m", "Synthetic annotated release", tag, commit], cwd=source, env=git_env,
                           check=True)
            verified_tag = verify(commit, tag, "--require-tag")
            self.assertEqual(verified_tag.returncode, 0, verified_tag.stderr)
            subprocess.run(["git", "-c", "user.name=Claudexx Fixture", "-c", "user.email=fixture@example.invalid",
                            "commit", "--allow-empty", "-qm", "Same package on a different commit"],
                           cwd=source, env=git_env, check=True)
            different_commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, env=git_env,
                                                       text=True).strip()
            same_package = verify(different_commit, tag)
            self.assertEqual(same_package.returncode, 0, same_package.stderr)
            wrong_tag = verify(different_commit, tag, "--require-tag")
            self.assertNotEqual(wrong_tag.returncode, 0)
            self.assertIn("fetched release tag must resolve", wrong_tag.stderr)

            subprocess.run(["git", "update-index", "--chmod=-x", "--", launcher],
                           cwd=source, env=git_env, check=True)
            subprocess.run(["git", "-c", "user.name=Claudexx Fixture", "-c", "user.email=fixture@example.invalid",
                            "commit", "-qm", "Remove launcher executable mode"], cwd=source, env=git_env, check=True)
            wrong_mode = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, env=git_env, text=True).strip()
            result = verify(wrong_mode, tag)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Unexpected committed mode for " + launcher, result.stderr)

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
