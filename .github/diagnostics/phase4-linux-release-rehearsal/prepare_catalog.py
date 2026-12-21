"""Reproduce the two Mac rehearsal packages inside a disposable offline checkout."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lifecycle import CHECKOUTS, PINS


PHASE4 = ('b87664c918bc57269e9e090b02a288d4c1e0afab', 'ade0e5839695b92ab02737cb1c7c2d1bcf30baa9')
PHASE4_ZIP = 'c7122d1d4d62362385846e55fa2938d058fd364aec9ace6243e8c45bb67294b7'
TIMES = {'rc': '1797844624 +0000', 'stable': '1797844657 +0000'}
VERSION_PATHS = ('.claude-plugin/plugin.json', '.codex-plugin/plugin.json', 'codexp_cli/VERSION')
PLUGIN = Path('plugins/claudexx')
CLONE = ('clone', '--quiet', '--no-checkout', '--no-tags', '--no-local', '--template=')
GIT = ('/usr/bin/git', '-c', 'core.hooksPath=/dev/null', '-c', 'core.autocrlf=false')


def require(condition, label):
    if not condition:
        raise ValueError(label)


def command(argv, cwd, label, *, env=None, expected=0):
    result = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    require(result.returncode == expected, label)
    require(len(result.stdout) <= 65_536 and len(result.stderr) <= 65_536, 'preparation-output-limit')
    return result


def git(root, *args, env=None):
    return command([*GIT, *args], root, 'fixture-git-' + args[0], env=env).stdout.decode('utf-8').strip()


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_ref(root, ref, expected):
    commit, tree = expected
    require(git(root, 'rev-parse', ref, ref + '^{tree}').splitlines() == [commit, tree], 'fixture-ref-pin')


def build(root, output, digest):
    command([sys.executable, '-IB', root / 'tools/build_plugin.py', output], root, 'fixture-build')
    require(file_digest(output) == digest, 'fixture-package-sha')


def change_version(root, previous, version):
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
    changed = [str(PLUGIN / path) for path in VERSION_PATHS]
    git(root, 'add', '--', *changed)
    require(set(git(root, 'diff', '--cached', '--name-only').splitlines()) == set(changed), 'fixture-version-only')


def commit_version(root, label, parent):
    target, tree = CHECKOUTS[label]
    version, _ = PINS[label]
    require(git(root, 'write-tree') == tree and git(root, 'rev-parse', 'HEAD') == parent, 'fixture-version-tree')
    name = 'Claudexx private fixture'
    address = 'private-fixture@users.noreply.github.com'
    identity = {f'GIT_{role}_{key}': value for role in ('AUTHOR', 'COMMITTER')
                for key, value in (('NAME', name), ('EMAIL', address), ('DATE', TIMES[label]))}
    git(root, 'commit', '--quiet', '--no-gpg-sign', '-m', f'Private distribution rehearsal metadata {version}',
        env={**os.environ, **identity})
    verify_ref(root, 'HEAD', CHECKOUTS[label])
    require(git(root, 'rev-parse', 'HEAD^') == parent, 'fixture-version-parent')
    git(root, 'update-ref', f'refs/heads/fixture-{label}', target)


def check_local_tag(root, label, output):
    commit, _ = CHECKOUTS[label]
    version, digest = PINS[label]
    tag = f'v{version}'
    sums = output.with_suffix('.SHA256SUMS')
    sums.write_text(f'{digest}  {output.name}\n')
    bootstrap = ('from pathlib import Path; import runpy,sys; tools=Path("tools").resolve(strict=True); '
                 'sys.path.insert(0,str(tools)); runpy.run_path(str(tools/"check_distribution.py"),run_name="__main__")')
    args = [sys.executable, '-IB', '-c', bootstrap, '--commit', commit, '--release-tag', tag,
            '--archive', output, '--sha256sums', sums, '--require-tag']
    rejected = command(args, root, 'fixture-missing-tag', expected=2)
    require(b'The fetched release tag must resolve to the exact reviewed commit.' in rejected.stderr, 'fixture-tag-reason')
    git(root, 'tag', tag, commit)
    command(args, root, 'fixture-exact-tag')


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


def prepare(source, author, market, published_beta4):
    git(author.parent, *CLONE, '--branch', 'beta6', source.as_uri(), str(author))
    for name, expected in (('beta4', CHECKOUTS['beta4']), ('beta6', CHECKOUTS['beta6']), ('phase4', PHASE4)):
        verify_ref(author, f'refs/remotes/origin/{name}', expected)
        git(author, 'update-ref', f'refs/heads/{name}', expected[0])
    git(author, 'remote', 'remove', 'origin')
    require(not git(author, 'remote') and not git(author, 'tag', '--list'), 'fixture-author-isolation')
    require(file_digest(published_beta4) == PINS['beta4'][1], 'fixture-published-zip')
    git(author, 'checkout', '--quiet', '--detach', CHECKOUTS['beta6'][0])
    build(author, market / 'beta6.zip', PINS['beta6'][1])
    (market / 'beta4.zip').write_bytes(published_beta4.read_bytes())
    git(author, 'checkout', '--quiet', '--detach', PHASE4[0])
    original = author.parent / 'phase4.zip'
    build(author, original, PHASE4_ZIP)
    for label, previous, parent in (('rc', '0.3.0-beta.6', PHASE4[0]), ('stable', '1.0.0-rc.1', CHECKOUTS['rc'][0])):
        version, digest = PINS[label]
        change_version(author, previous, version)
        commit_version(author, label, parent)
        output = market / f'{label}.zip'
        build(author, output, digest)
        verify_version_members(original, output, version)
        require(not git(author, 'status', '--porcelain'), 'fixture-author-dirty')
    catalog = market / 'catalog'
    require(not git(author, 'remote') and not git(author, 'tag', '--list'), 'fixture-author-isolation')
    git(market, *CLONE, '--branch', 'fixture-stable', author.as_uri(), str(catalog))
    for label in ('beta4', 'beta6', 'rc', 'stable'):
        branch = label if label in ('beta4', 'beta6') else f'fixture-{label}'
        verify_ref(catalog, f'refs/remotes/origin/{branch}', CHECKOUTS[label])
        git(catalog, 'update-ref', f'refs/heads/{branch}', CHECKOUTS[label][0])
    git(catalog, 'remote', 'remove', 'origin')
    require(not git(catalog, 'remote') and not git(catalog, 'tag', '--list'), 'fixture-catalog-isolation')
    for label in ('rc', 'stable'):
        git(author, 'checkout', '--quiet', '--detach', CHECKOUTS[label][0])
        check_local_tag(author, label, market / f'{label}.zip')
        print(json.dumps({'snapshot': label, 'commit_verified': True, 'zip_verified': True,
                          'only_three_version_members_changed': True, 'local_tag_verified': True}), flush=True)
    print(json.dumps({'offline_catalog_prepared': True, 'snapshots': 4, 'remotes': 0, 'tags': 0}), flush=True)


if __name__ == '__main__':
    try:
        prepare(Path('/fixture/catalog-input.git'), Path('/fixture/author'), Path('/fixture/market'), Path('/assets/beta4.zip'))
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        label = str(error)
        if isinstance(error, ValueError) and label.startswith('fixture-') and label.replace('-', '').isalnum():
            print('Preparation failed:', label, file=sys.stderr)
        else:
            print('Preparation failed:', type(error).__name__, file=sys.stderr)
        raise SystemExit(1) from None
