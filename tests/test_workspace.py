"""Metadata in disposable directories, including real Git worktrees."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from codexp_cli import bridge, codexp, history, workspace as ws
from presentation_cases import case, user


class Workspace(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "workspace"
        self.root.mkdir()
        self.file = self.root / "sample.txt"
        self.file.write_text("before")
        env = patch.dict(os.environ, {"HOME": str(self.base), "GIT_CONFIG_NOSYSTEM": "1",
                                      "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": "file"})
        env.start()
        self.addCleanup(env.stop)
        paths = patch.object(history, "PROJECTS", self.base)
        paths.start()
        self.addCleanup(paths.stop)

    def test_conflict_and_filtered_rename(self):
        data = b"UU sample.txt\0AU .env\0R  target.txt\0before.txt\0 D old.txt\0?? new.txt\0"
        old = ws.capture(self.root, {}, data)
        self.assertEqual(old["files"]["target.txt"][2], "before.txt")
        self.assertEqual(old["files"]["old.txt"][1], "absent")
        report = ws.compare(None, old)
        self.assertEqual(report["git_conflict"], ["sample.txt"])
        self.assertEqual(report["hidden_conflicts"], 1)
        self.assertNotIn(".env", json.dumps([old, ws.evidence(report)]))
        self.assertIn("withheld", ws.notice(report))

    def test_physical_replacement_and_symlinks(self):
        old = ws.capture(self.root, {}, None, relevant=["sample.txt"])
        for entry in ("../escape", "/outside", "keys/private.pem", "api_key.txt", r"\windows", "logs/.env"):
            self.assertIsNone(ws.relative(self.root, entry))
        (self.root / "shortcut").symlink_to(self.file)
        self.assertIsNone(ws.stamp(self.root, "shortcut"))
        self.root.rename(self.base / "previous")
        with self.assertRaises(history.TransferError):
            ws.guard({"workspace_v1": old}, self.root)
        self.root.mkdir()
        with self.assertRaises(history.TransferError):
            ws.guard({"workspace_v1": old}, self.root)

    def test_no_git_unknown_and_overlapping(self):
        names = ["sample.txt"]
        initial = ws.capture(self.root, {}, None, relevant=names)
        self.file.write_text("after an edit")
        final = ws.capture(self.root, {}, None, initial)
        self.assertEqual(ws.compare(initial, final), {"external_or_unknown": names})
        self.assertEqual(ws.compare(initial, final, claude=names), {})
        self.assertEqual(ws.compare(initial, final, codex=names), {})
        self.assertEqual(ws.compare(initial, final, claude=names, codex=names), {"possible_overlap": names})
        self.assertFalse(ws.compare(final, final, claude=names, codex=names))

    def test_limits_and_sensitive_names(self):
        name = "Private-Person-Report.txt"
        (self.root / name).touch()
        old = ws.capture(self.root, {}, b"")
        updated = ws.capture(self.root, {}, ("?? " + name).encode() + b"\0", old)
        changes = ws.compare(old, updated)
        self.assertEqual(ws.evidence(changes), {"external_or_unknown": {"count": 1}})
        self.assertNotIn(name, json.dumps(ws.evidence(changes)))
        initial = ws.capture(self.root, {"status_verified": False}, None)
        self.assertTrue(ws.compare(None, initial)["partial"])
        self.assertNotIn(name, ws.notice(changes))
        self.assertTrue(ws.compare(updated, ws.capture(self.root, {}, None, updated))["partial"])
        state = {"return_pending": {"receipt": "one"}, "return_attempt": {"receipt": "one", "prompt": "p"},
                 "codex_paths_v1": ["sample.txt"]}
        self.assertTrue(ws.shared_paths(state))
        self.assertTrue(ws.shared_paths({**state, "workspace_stop_v1": "other"}))
        state.update(workspace_stop_v1="p")
        self.assertFalse(ws.shared_paths(state))
        self.assertTrue(ws.shared_paths({**state, "return_failure": {"receipt": "one"}}))
        self.assertTrue(ws.shared_paths({**state, "return_attempt": {"receipt": "other"}}))

    def test_cap_and_branch_change(self):
        raw = b"".join(f"?? temp{i}\0".encode() for i in range(500))
        old = ws.capture(self.root, {"branch": "old", "head": "abcdef"}, b"")
        updated = ws.capture(self.root, {"branch": "new", "head": "123456"}, raw, old)
        self.assertLessEqual(len(updated["files"]), ws.CAP)
        changes = ws.compare(old, updated)
        self.assertTrue(all(changes[k] for k in ("head_changed", "branch_changed", "partial")))

    def test_unmerged_git_index_is_reported_without_changes(self):
        def git(*args, data=b""):
            return subprocess.check_output(["git", *args], input=data, cwd=self.root)
        git("init", "-q")
        entries = []
        for stage, contents in enumerate((b"original", b"first", b"second"), start=1):
            blob = git("hash-object", "-w", "--stdin", data=contents).strip()
            entries.append(b"100644 " + blob + b" %d\tsample.txt\n" % stage)
        git("update-index", "--index-info", data=b"".join(entries))
        before = (self.root / ".git/index").read_bytes()
        snapshots = {}
        root, projects = codexp.project_state(str(self.root), [
            {"cwd": str(self.root), "paths": json.dumps(["sample.txt"]), "appearances": 2}
        ], statuses=snapshots)
        observation = ws.capture(root, projects[0], snapshots[str(root)])
        self.assertEqual(ws.compare(None, observation)["git_conflict"], ["sample.txt"])
        self.assertEqual(before, (self.root / ".git/index").read_bytes())
        self.assertEqual(self.file.read_text(), "before")

    def test_git_inventory_does_not_change_index(self):
        # Setup commands only in brand new test repositories.
        def git(folder, *args):
            subprocess.check_call(["git", "-c", "user.name=Fixture", "-c",
                                   "user.email=fixture@example.invalid", *args], cwd=folder,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sibling, other = self.base / "parallel", self.base / "separate"
        other.mkdir()
        for folder in (self.root, other):
            git(folder, "init", "-q")
            git(folder, "add", ".")
            git(folder, "commit", "--allow-empty", "-qm", "Synthetic baseline")
        git(self.root, "worktree", "add", "-qb", "side", str(sibling))
        git(self.root, "mv", "sample.txt", "renamed.txt")
        (self.root / "new.txt").touch()
        (sibling / "sample.txt").write_text("changed")
        before = (self.root / ".git/index").read_bytes()
        snapshots = {}
        paths = [self.root, sibling, other]
        _, projects = codexp.project_state(str(self.root),
            [{"cwd": str(p), "paths": json.dumps(["sample.txt"]), "appearances": 3 if p == self.root else 1}
             for p in paths], statuses=snapshots)
        self.assertEqual(len(projects), 3)
        self.assertEqual(projects[0]["staged"], 1)
        self.assertEqual(projects[0]["untracked"], 1)
        self.assertEqual(sum(p["unstaged"] for p in projects), 1)
        self.assertEqual(ws.capture(self.root, projects[0], snapshots[str(self.root)])
                         ["files"]["renamed.txt"][2], "sample.txt")
        # Separate receipts in two worktrees of one repository. A role cue
        # must not bring a decision or a Git observation from the other tree.
        choices = {str(self.root): "Quartz", str(sibling): "Slate"}
        observed = {p["root"]: p for p in projects}
        self.assertTrue(set(choices) <= observed.keys())
        for path, choice in choices.items():
            packet = case("map-" + choice, [user(f"Decision: use {choice}.")]).packet
            packet["verified_projects"] = [observed[path]]
            rendered = bridge.render(packet, initial=True, launcher="/synthetic/codexp")
            self.assertIn(f'"user choice":"Decision: use {choice}."', rendered)
            header = json.loads(rendered.split("\n")[1])
            self.assertEqual(header["verified_projects"], bridge.project_evidence([observed[path]]))
            self.assertEqual(header["verified_projects"][0]["root"], path)
            for outside, other_choice in choices.items():
                if outside != path:
                    self.assertNotIn(other_choice, rendered)
                    self.assertNotIn(outside, rendered)
        self.assertEqual(before, (self.root / ".git/index").read_bytes())
