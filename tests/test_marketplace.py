"""Contract checks for the Claude marketplace without opening any agent profile."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4

from codexp_cli import bridge, history, platform_paths


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "claudexx"
NAME = "claudexx:to-codex"


class MarketplaceTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="claudexx-marketplace-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        package = self.root / "installed plugin"
        package.mkdir()
        for directory in ("bin", "codexp_cli", "hooks", "skills", ".claude-plugin"):
            shutil.copytree(PLUGIN / directory, package / directory, ignore=shutil.ignore_patterns("__pycache__"))
        self.package = package
        self.launcher = package / "bin" / "codexp"
        shutil.copyfile(PLUGIN / "LICENSE", package / "LICENSE")
        self.home = self.root / "home"
        self.profile = self.home / "isolated-profile"
        project = self.profile / "projects" / "-synthetic"
        project.mkdir(parents=True)
        self.sid = str(uuid4())
        self.transcript = project / f"{self.sid}.jsonl"
        self.transcript.touch()
        self.env = {
            "PATH": os.environ.get("PATH") or os.defpath,
            "HOME": str(self.home),
            "CODEX_HOME": str(self.root / "codex"),
            "CODEXP_HOME": str(self.root / "state"),
            "CLAUDE_CONFIG_DIR": str(self.profile),
        }
        self.event = {"hook_event_name": "UserPromptExpansion", "expansion_type": "slash_command",
                      "command_name": NAME, "command_source": "plugin", "session_id": self.sid,
                      "transcript_path": str(self.transcript)}
        fake_bin = self.root / "fake-bin"
        fake_bin.mkdir()
        self.clipboard = self.root / "clipboard.txt"
        fake_clipboard = fake_bin / "pbcopy"
        fake_clipboard.write_text('#!/bin/sh\ncat > "$FAKE_CLIPBOARD"\n')
        fake_clipboard.chmod(0o700)
        fake_reader = fake_bin / "pbpaste"
        fake_reader.write_text('#!/bin/sh\nif [ "$FAKE_CLIPBOARD_REPLACED" = 1 ]; then\n'
                               '  printf "unrelated fixture content"\nelse\n  cat "$FAKE_CLIPBOARD"\nfi\n')
        fake_reader.chmod(0o700)
        self.env["PATH"] = str(fake_bin) + os.pathsep + self.env["PATH"]
        self.env["FAKE_CLIPBOARD"] = str(self.clipboard)

    def event_result(self, hook, payload, **env):
        result = subprocess.run([self.launcher, hook], input=json.dumps(payload), check=True, text=True,
                                capture_output=True, env=self.env | env, timeout=5)
        return json.loads(result.stdout) if result.stdout else None

    def test_marketplace_entry_and_namespaced_hook_match(self):
        marketplace = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
        plugin = json.loads((self.package / ".claude-plugin" / "plugin.json").read_text())
        entry, = marketplace["plugins"]
        self.assertEqual(PLUGIN, (ROOT / entry["source"]).resolve())
        self.assertEqual(entry["name"], plugin["name"])
        self.assertTrue((self.package / "skills" / "to-codex" / "SKILL.md").is_file())
        hooks = json.loads((self.package / "hooks" / "hooks.json").read_text())["hooks"]
        record, = hooks["UserPromptExpansion"]
        self.assertIsNotNone(re.fullmatch(record["matcher"], NAME))
        self.assertIsNone(re.fullmatch(record["matcher"], "to-codex"))
        job, = record["hooks"]
        self.assertEqual(job["onFailure"], "block")
        self.assertEqual(job["command"], "python3")
        self.assertEqual(job["args"], ["-I", "-B", "${CLAUDE_PLUGIN_ROOT}/bin/codexp.py", "_mod-required"])
        executable = [job["command"], *(part.replace("${CLAUDE_PLUGIN_ROOT}", str(self.package))
                                        for part in job["args"])]
        actual = subprocess.check_output(executable, input=json.dumps(self.event), env=self.env, text=True, timeout=5)
        self.assertEqual(json.loads(actual)["decision"], "block")
        version = subprocess.check_output([self.launcher, "--version"], env=self.env, text=True).strip()
        self.assertEqual(version, plugin["version"])

    def test_marketplace_guard_only_reports_unavailable_mod(self):
        result = self.event_result("_mod-required", self.event)
        self.assertEqual(result["decision"], "block")
        self.assertIn("could not load its Mod", result["reason"])
        self.assertNotIn("--from-claude", result["reason"])

    def test_plugin_blocks_expansion_and_prints_its_bundled_command(self):
        result = self.event_result("_plugin-hook", self.event | {"command_args": "--deep --no-copy"},
                                   CLAUDE_PLUGIN_OPTION_CLAUDE_COMMAND="example-profile")
        self.assertEqual(result["decision"], "block")
        status, blank, command = result["reason"].splitlines()
        self.assertTrue(status.startswith("Copy the Codex command below"))
        self.assertEqual(blank, "")
        self.assertEqual(shlex.split(command),
                         [str(self.launcher), "--from-claude", self.sid, "--profile-dir", str(self.profile),
                          "--deep", "--offer-return", "--default-claude-command", "example-profile"])
        self.assertFalse(self.clipboard.exists())
        self.assertFalse((self.root / "state").exists())

    @unittest.skipUnless(sys.platform == "darwin", "macOS clipboard is simulated")
    def test_bare_plugin_command_copies_max_and_offers_return_without_an_alias(self):
        result = self.event_result("_plugin-hook", self.event)
        self.assertEqual(result["decision"], "block")
        status, blank, command = result["reason"].splitlines()
        self.assertIn("Codex command copied", status)
        self.assertEqual(blank, "")
        self.assertEqual(shlex.split(command),
                         [str(self.launcher), "--from-claude", self.sid, "--profile-dir", str(self.profile),
                          "--max", "--offer-return"])
        self.assertEqual(self.clipboard.read_text(), command)
        self.assertFalse((self.root / "state").exists())

    @unittest.skipUnless(sys.platform == "darwin", "macOS clipboard is simulated")
    def test_command_is_visible_when_clipboard_readback_does_not_match(self):
        result = self.event_result("_plugin-hook", self.event, FAKE_CLIPBOARD_REPLACED="1")
        status, blank, command = result["reason"].splitlines()
        self.assertIn("Clipboard unverified", status)
        self.assertEqual(blank, "")
        self.assertEqual(self.clipboard.read_text(), command)
        self.assertIn(self.sid, shlex.split(command))
        self.assertNotIn("unrelated fixture content", result["reason"])

    def test_explicit_commands_and_opt_out_override_marketplace_defaults(self):
        result = self.event_result("_plugin-hook", self.event | {"command_args":
                                   "--standard --no-copy --no-offer-return --claude-command profile-b "
                                   "--codex-command team-codex"}, CLAUDE_PLUGIN_OPTION_CLAUDE_COMMAND="profile-a")
        self.assertEqual(shlex.split(result["reason"].splitlines()[-1]),
                         [str(self.launcher), "--from-claude", self.sid, "--profile-dir", str(self.profile),
                          "--claude-command", "profile-b", "--codex-command", "team-codex"])
        self.assertFalse(self.clipboard.exists())

    def test_plugin_rejects_other_source_profile_and_command(self):
        for event, env in (
            (self.event | {"command_source": "user"}, {}),
            (self.event | {"command_name": "to-codex"}, {}),
            (self.event, {"CLAUDE_CONFIG_DIR": ""}),
            (self.event, {"CLAUDE_CONFIG_DIR": str(self.home / ".claude")}),
            (self.event, {"CLAUDE_CONFIG_DIR": str(self.home / "other-profile")}),
            (self.event | {"command_args": "--offer-return"}, {"CLAUDE_PLUGIN_OPTION_CLAUDE_COMMAND": "bad;cmd"}),
            (self.event | {"command_args": "--claude-command 'unsafe;cmd'"}, {}),
            (self.event | {"command_args": "--codex-command"}, {}),
            (self.event | {"command_args": "--no-copy --copy"}, {}),
            (self.event | {"command_args": "--no-offer-return --copy-return"}, {}),
        ):
            with self.subTest(event=event, env=env):
                output = self.event_result("_plugin-hook", event, **env)
                self.assertEqual(output["decision"], "block")
                self.assertNotIn("--from-claude", output["reason"])

    def test_return_evidence_names_the_cached_launcher_when_bounded(self):
        value = {"source": self.sid, "receipt": str(uuid4()), "verified_projects": [],
                 "records": [{"kind": "userMessage", "text": "fictitious"}]}
        text = bridge.render(value, initial=True, launcher=self.launcher)
        self.assertIn(shlex.quote(str(self.launcher)) + " return-history", text)
        long = bridge.render(value, initial=True, limit=500, launcher="/synthetic/" + "p" * 1000)
        self.assertLessEqual(len(long.encode()), 500)

    def test_return_hooks_attach_and_confirm_using_plugin_launcher(self):
        state = platform_paths.profile_state(Path(self.env["CODEXP_HOME"]), self.profile)
        directory = state / "sessions" / self.sid
        for folder in reversed(directory.parents):
            if folder.is_relative_to(Path(self.env["CODEXP_HOME"])):
                folder.mkdir(mode=0o700)
        directory.mkdir(mode=0o700)
        binding_file = directory / "binding.json"
        binding = {"uuid": self.sid, "thread_id": str(uuid4())}
        record = {"kind": "agentMessage", "text": "fictitious decision"}
        packet = bridge.prepare(directory, binding, binding_file, [record],
                                ({"id": "test-turn", "digest": "test"}, []), [])
        submitted = self.event | {"hook_event_name": "UserPromptSubmit",
                                  "prompt_id": str(uuid4()),
                                  "prompt": bridge.prompt(self.sid, packet["receipt"])}
        wrong_scope = self.event_result("_plugin-return-hook", submitted, CLAUDE_CONFIG_DIR="")
        self.assertEqual(wrong_scope["decision"], "block")
        context = self.event_result("_plugin-return-hook", submitted)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("fictitious decision", context)
        helper = shlex.split(next(line.removeprefix("Full evidence: ") for line in context.splitlines()
                                  if line.startswith("Full evidence: ")))[0]
        self.assertTrue(Path(helper).is_relative_to(Path(self.env["CODEXP_HOME"]) / "lookup"))
        self.assertEqual(Path(helper).read_bytes(), self.launcher.read_bytes())
        response = context.rsplit(": ", 1)[-1]
        self.assertTrue(response.startswith(bridge.review_marker(packet["receipt"]) + " "))
        completion = self.event | {"hook_event_name": "Stop",
                                   "prompt_id": submitted["prompt_id"],
                                   "last_assistant_message": response}
        with ThreadPoolExecutor(max_workers=2) as workers:
            attempts = [workers.submit(self.event_result, "_plugin-return-stop", completion) for _ in range(2)]
            self.assertEqual([attempt.result() for attempt in attempts], [None, None])
        checkpoint = json.loads(binding_file.read_text())["return_checkpoint"]
        self.assertEqual(checkpoint["last_receipt"], packet["receipt"])
        confirmed = binding_file.read_bytes()
        self.assertIsNone(self.event_result("_plugin-return-stop", completion))
        self.assertEqual(binding_file.read_bytes(), confirmed)


if __name__ == "__main__":
    unittest.main()
