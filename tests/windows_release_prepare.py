"""Reproduce the pinned rehearsal snapshots and ship only a local bundle to the test account."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

from windows_release_lifecycle import CHECKOUTS, PINS


PHASE4 = ('b87664c918bc57269e9e090b02a288d4c1e0afab', 'ade0e5839695b92ab02737cb1c7c2d1bcf30baa9')
PHASE4_ZIP = 'c7122d1d4d62362385846e55fa2938d058fd364aec9ace6243e8c45bb67294b7'
TIMES = {'rc': '1797844624 +0000', 'stable': '1797844657 +0000'}
VERSION_PATHS = ('.claude-plugin/plugin.json', '.codex-plugin/plugin.json', 'codexp_cli/VERSION')
PLUGIN = Path('plugins/claudexx')


def require(condition, label):
    if not condition:
        raise ValueError(label)


class Builder:
    def __init__(self, git_binary, scratch, env):
        self.home = scratch / "author-home"
        self.home.mkdir()
        hooks = scratch / "author-hooks"
        hooks.mkdir()
        self.env = {**env, "HOME": str(self.home), "USERPROFILE": str(self.home), "GIT_ALLOW_PROTOCOL": "file",
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0"}
        self.commands = [git_binary, "-c", f"core.hooksPath={hooks}", "-c", "core.autocrlf=false"]

    def command(self, argv, cwd, label, *, env=None, expected=0):
        result = subprocess.run(argv, cwd=cwd, env={**self.env, **(env or {})}, stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=60)
        require(result.returncode == expected, label)
        require(len(result.stdout) <= 65_536 and len(result.stderr) <= 65_536, "preparation-output-limit")
        return result

    def git(self, root, *args, env=None):
        data = self.command([*self.commands, *args], root, "fixture-git-" + args[0], env=env).stdout
        return data.decode("utf-8").strip()


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_ref(builder, root, ref, expected):
    commit, tree = expected
    require(builder.git(root, 'rev-parse', ref, ref + '^{tree}').splitlines() == [commit, tree], 'fixture-ref-pin')


def build(builder, root, output, digest):
    builder.command([sys.executable, '-IB', root / 'tools/build_plugin.py', output], root, 'fixture-build')
    require(file_digest(output) == digest, 'fixture-package-sha')


def change_version(builder, root, previous, version):
    for name in VERSION_PATHS:
        path = root / PLUGIN / name
        before = path.read_bytes()
        if name == 'codexp_cli/VERSION':
            require(before == (previous + '\n').encode(), 'fixture-original-version')
            after = (version + '\n').encode()
        else:
            metadata = json.loads(before)
            needle = f'"version": "{previous}"'.encode()
            require(metadata['version'] == previous and before.count(needle) == 1, 'fixture-original-manifest')
            after = before.replace(needle, f'"version": "{version}"'.encode(), 1)
            metadata['version'] = version
            require(json.loads(after) == metadata, 'fixture-manifest-delta')
        path.write_bytes(after)
    changed = [(PLUGIN / path).as_posix() for path in VERSION_PATHS]
    builder.git(root, 'add', '--', *changed)
    require(set(builder.git(root, 'diff', '--cached', '--name-only').splitlines()) == set(changed), 'fixture-version-only')


def commit_version(builder, root, label, parent):
    target, tree = CHECKOUTS[label]
    version, _ = PINS[label]
    require(builder.git(root, 'write-tree') == tree and builder.git(root, 'rev-parse', 'HEAD') == parent, 'fixture-version-tree')
    name = 'Claudexx private fixture'
    address = 'private-fixture@users.noreply.github.com'
    identity = {f'GIT_{role}_{key}': value for role in ('AUTHOR', 'COMMITTER')
                for key, value in (('NAME', name), ('EMAIL', address), ('DATE', TIMES[label]))}
    builder.git(root, 'commit', '--quiet', '--no-gpg-sign', '-m', f'Private distribution rehearsal metadata {version}',
                env=identity)
    verify_ref(builder, root, 'HEAD', CHECKOUTS[label])
    require(builder.git(root, 'rev-parse', 'HEAD^') == parent, 'fixture-version-parent')
    builder.git(root, 'update-ref', f'refs/heads/fixture-{label}', target)


def check_local_tag(builder, root, label, output):
    commit, _ = CHECKOUTS[label]
    version, digest = PINS[label]
    tag = f'v{version}'
    sums = root.parent / f'{label}.SHA256SUMS'
    sums.write_text(f'{digest}  {output.name}\n')
    bootstrap = ('from pathlib import Path; import runpy,sys; tools=Path("tools").resolve(strict=True); '
                 'sys.path.insert(0,str(tools)); runpy.run_path(str(tools/"check_distribution.py"),run_name="__main__")')
    args = [sys.executable, '-IB', '-c', bootstrap, '--commit', commit, '--release-tag', tag,
            '--archive', output, '--sha256sums', sums, '--require-tag']
    rejected = builder.command(args, root, 'fixture-missing-tag', expected=2)
    require(b'The fetched release tag must resolve to the exact reviewed commit.' in rejected.stderr, 'fixture-tag-reason')
    builder.git(root, 'tag', tag, commit)
    builder.command(args, root, 'fixture-exact-tag')


def verify_version_members(base, changed, version):
    with zipfile.ZipFile(base) as old, zipfile.ZipFile(changed) as new:
        names = old.namelist()
        require(len(names) == len(set(names)) == 32 and new.namelist() == names and new.testzip() is None,
                'fixture-package-inventory')
        for member in names:
            oinfo, ninfo = old.getinfo(member), new.getinfo(member)
            require(oinfo.external_attr == ninfo.external_attr and oinfo.date_time == ninfo.date_time, 'fixture-package-mode')
            content = old.read(member)
            if member in VERSION_PATHS:
                require(content.count(b'0.3.0-beta.6') == 1, 'fixture-version-token')
                content = content.replace(b'0.3.0-beta.6', version.encode(), 1)
            require(new.read(member) == content, 'fixture-package-byte-delta')


def prepare(source, scratch, git_binary, env):
    builder = Builder(git_binary, scratch, env)
    author = scratch / "author"
    author.mkdir()
    market = scratch / "snapshots"
    market.mkdir()
    builder.git(author, "init", "--quiet", "--template=")
    revisions = (CHECKOUTS["beta6"][0], PHASE4[0])
    builder.git(author, "fetch", "--quiet", "--no-tags", source.as_uri(), *revisions)
    for expected in (CHECKOUTS["beta6"], PHASE4):
        verify_ref(builder, author, expected[0], expected)
    require(not builder.git(author, "remote") and not builder.git(author, "tag", "--list"), "fixture-author-isolation")
    builder.git(author, "checkout", "--quiet", "--detach", CHECKOUTS["beta6"][0])
    builder.git(author, "update-ref", "refs/heads/fixture-beta6", CHECKOUTS["beta6"][0])
    build(builder, author, market / "beta6.zip", PINS["beta6"][1])
    builder.git(author, "checkout", "--quiet", "--detach", PHASE4[0])
    original = scratch / "phase4.zip"
    build(builder, author, original, PHASE4_ZIP)
    for label, previous, parent in (("rc", "0.3.0-beta.6", PHASE4[0]),
                                    ("stable", "1.0.0-rc.1", CHECKOUTS["rc"][0])):
        version, digest = PINS[label]
        change_version(builder, author, previous, version)
        commit_version(builder, author, label, parent)
        output = market / f"{label}.zip"
        build(builder, author, output, digest)
        verify_version_members(original, output, version)
        require(not builder.git(author, "status", "--porcelain"), "fixture-author-dirty")
    bundle = market / "catalog.bundle"
    builder.git(author, "bundle", "create", str(bundle), *[f"refs/heads/fixture-{label}" for label in PINS])
    entries = builder.git(author, "bundle", "list-heads", str(bundle)).splitlines()
    require(len(entries) == len(PINS) and set(entries) ==
            {f"{CHECKOUTS[label][0]} refs/heads/fixture-{label}" for label in PINS}, "fixture-bundle-refs")
    for label in ("rc", "stable"):
        builder.git(author, "checkout", "--quiet", "--detach", CHECKOUTS[label][0])
        check_local_tag(builder, author, label, market / f"{label}.zip")
        print(json.dumps({"snapshot": label, "commit_verified": True, "zip_verified": True,
                          "only_three_version_members_changed": True, "local_tag_verified": True}), flush=True)
    require(not builder.git(author, "remote"), "fixture-author-remotes")
    return market
