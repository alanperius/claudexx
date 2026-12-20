"""Compare Windows marketplace caches with the known beta.5 ZIP under forced Git CRLF."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from codexp_cli.package_files import read_member


ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = 'https://github.com/alanperius/claudexx.git'
BRANCH = 'main'
VERSION = '0.3.0-beta.5'
DIGEST = '2572e67c6bf610a98184412eee4543d2f6bdf4b7f142c795fadad9a0cda69363'
MEMBERS = (
    '.claude-plugin/plugin.json',
    '.codex-plugin/plugin.json',
    'LICENSE',
    'bin/codexp',
    'codex-skills/to-claude/SKILL.md',
    'codexp_cli/VERSION',
    'codexp_cli/__init__.py',
    'codexp_cli/__main__.py',
    'codexp_cli/bridge.py',
    'codexp_cli/codex_plugin.py',
    'codexp_cli/codexp.py',
    'codexp_cli/delivery.py',
    'codexp_cli/history.py',
    'codexp_cli/package_files.py',
    'codexp_cli/picker.py',
    'codexp_cli/platform_paths.py',
    'codexp_cli/progress.py',
    'codexp_cli/provenance.py',
    'codexp_cli/retrieval.py',
    'codexp_cli/runtime.py',
    'codexp_cli/selection.py',
    'codexp_cli/storage.py',
    'codexp_cli/transport.py',
    'hooks/codex-return.py',
    'hooks/codex.json',
    'hooks/hooks.json',
    'hooks/register.js',
    'skills/to-codex/SKILL.md',
)


def command(label, arguments, directory, env, *, optional=False, limit=90):
    with tempfile.TemporaryFile() as logs:
        try:
            result = subprocess.run(arguments, cwd=directory, env=env, stdin=subprocess.DEVNULL,
                                    stdout=logs, stderr=subprocess.STDOUT, timeout=limit)
        except subprocess.TimeoutExpired:
            if optional:
                print(f'{label} timed out.', flush=True)
                return None
            raise RuntimeError(f'{label} timed out.') from None
        size = logs.seek(0, os.SEEK_END)
        logs.seek(max(0, size - 4096))
        output = logs.read(4096)
    if result.returncode:
        text = output.decode(errors='replace').lower()
        categories = {'could not read username': 'Git authentication requested', 'dubious ownership': 'Git ownership mismatch',
                      "transport 'file' not allowed": 'file transport refused', "transport 'https' not allowed": 'HTTPS transport refused',
                      'does not appear to be a git repository': 'local repository unavailable',
                      'cannot run git-upload-pack': 'Git upload helper unavailable',
                      'could not read from remote repository': 'Git could not open the fixture source',
                      'could not resolve': 'Git name resolution failed', 'failed to clone': 'clone failed',
                      'not found': 'file unavailable', 'access is denied': 'access denied', 'ssl': 'Git TLS failed'}
        reason = next((name for marker, name in categories.items() if marker in text), 'unclassified')
        print(f'{label} returned {result.returncode} ({reason}).', flush=True)
        if optional:
            return None
        raise RuntimeError(f'{label} did not complete.')
    return output


def verify_package(directory):
    if directory.resolve(strict=True) != directory:
        raise ValueError('The cache path is not a physical directory.')
    inventory = {file.relative_to(directory).as_posix() for file in directory.rglob('*')
                 if file.is_file() or file.is_symlink()}
    if inventory != set(MEMBERS):
        raise RuntimeError('The installed inventory differs from the verified package.')
    content_hash = hashlib.sha256()
    for name in MEMBERS:
        content_hash.update(name.encode() + b'\x00' + hashlib.sha256(read_member(directory, Path(name))).digest())
    if content_hash.hexdigest() != DIGEST:
        raise RuntimeError('The installed bytes differ from the verified release candidate.')
    return content_hash.hexdigest()


def marketplace(codex, claude):
    return (
        ('Codex', codex, 'CODEX_HOME', 'claudexx-local', 'add'),
        ('Claude', claude, 'CLAUDE_CONFIG_DIR', 'claudexx-marketplace', 'install'),
    )


def installed_package(env, home, catalog):
    return Path(env[home]) / 'plugins/cache' / catalog / 'claudexx' / VERSION


def installed_status(result, env, home, catalog):
    if result is None:
        return 'install-failed'
    try:
        verify_package(installed_package(env, home, catalog))
    except (RuntimeError, ValueError, OSError):
        return 'cache-differs'
    return 'exact-cache'


def install_public(codex, claude, work, workspace, git, env, revision):
    def public_head():
        result = command('Public Git branch check', [git, 'ls-remote', '--exit-code', REPOSITORY,
                                                    f'refs/heads/{BRANCH}'], workspace, env)
        assert result.split(b'\t')[0].decode('ascii') == revision

    public_head()
    direct = {}
    versions = {codex: (b'0.178.0', b'codex-cli 0.178.0'),
                claude: (b'2.1.347', b'2.1.347 (Claude Code)')}
    for label, binary, home, catalog, action in marketplace(codex, claude):
        assert command(f'{label} version', [binary, '--version'], workspace, env).strip() in versions[binary]
        if label == 'Codex':
            market_args = (REPOSITORY, '--ref', BRANCH)
            cli_env = env
        else:
            market_args = (f'{REPOSITORY}#{BRANCH}',)
            cli_env = {**env, 'GIT_ALLOW_PROTOCOL': 'https:file'}
        added = command(f'{label} direct HTTPS catalog', [binary, 'plugin', 'marketplace', 'add', *market_args],
                        workspace, cli_env, optional=True)
        if added is None:
            direct[label] = 'catalog-failed'
            continue
        installed = command(f'{label} direct HTTPS install', [binary, 'plugin', action, f'claudexx@{catalog}'],
                            workspace, cli_env, optional=True)
        if installed is None:
            direct[label] = 'install-failed'
            continue
        direct[label] = installed_status(installed, cli_env, home, catalog)

    checkout = work / 'direct-checkout'
    command('Git checkout of the exact HTTPS ref', [git, 'clone', '--quiet', '--single-branch', '--depth', '1',
                                                  '--no-tags', '--branch', BRANCH, REPOSITORY, checkout], workspace, env)
    assert command('Verified catalog commit', [git, 'rev-parse', 'HEAD'], checkout, env).strip().decode('ascii') == revision
    assert command('Git launcher mode', [git, 'ls-tree', 'HEAD', '--', 'plugins/claudexx/bin/codexp'],
                   checkout, env).startswith(b'100755 blob ')
    assert verify_package(checkout / 'plugins/claudexx') == DIGEST
    verified_env = new_profiles(work / 'verified local profiles', {**env, 'GIT_ALLOW_PROTOCOL': 'file'})
    for label, binary, home, catalog, action in marketplace(codex, claude):
        command(f'{label} verified local catalog', [binary, 'plugin', 'marketplace', 'add', checkout], workspace, verified_env)
        command(f'{label} verified local install', [binary, 'plugin', action, f'claudexx@{catalog}'], workspace, verified_env)
        assert verify_package(installed_package(verified_env, home, catalog)) == DIGEST
    # Exercise the documented combined install separately from marketplace add.
    source = f'{REPOSITORY}#{BRANCH}'
    documented_env = new_profiles(work / 'documented install profiles', {**env, 'GIT_ALLOW_PROTOCOL': 'https:file'})
    installed = command('Claude documented one-command install',
                        [claude, 'plugin', 'install', 'claudexx', '--marketplace', source],
                        workspace, documented_env, optional=True)
    documented = installed_status(installed, documented_env, 'CLAUDE_CONFIG_DIR', 'claudexx-marketplace')

    public_head()
    if direct.get('Codex') != 'exact-cache':
        raise RuntimeError('Direct Codex HTTPS from normalized public main did not match the reviewed ZIP.')
    return {'version': VERSION, 'auto_crlf': True, 'direct_https': direct,
            'claude_documented_install': documented,
            'verified_anonymous_https_checkout_with_local_catalogs': ['Codex', 'Claude'],
            'package_members_per_cli': len(MEMBERS), 'sha256_inventory': DIGEST, 'prompts_submitted': 0}


def new_profiles(root, base):
    paths = {key: root / name for key, name in (('USERPROFILE', 'home'), ('APPDATA', 'roaming'),
                                                ('LOCALAPPDATA', 'local'), ('CLAUDE_CONFIG_DIR', 'claude'),
                                                ('CODEX_HOME', 'codex'))}
    for path in paths.values():
        path.mkdir(parents=True)
    return {**base, **{key: str(path) for key, path in paths.items()}, 'HOME': str(paths['USERPROFILE'])}


def install(codex, claude, temporary, revision):
    work = temporary / 'public HTTPS fixture'
    workspace = temporary / 'workspace'
    workspace.mkdir()
    git_directory = Path(os.environ['SYSTEMROOT']).parent / 'Program Files' / 'Git' / 'cmd'
    git = git_directory / 'git.exe'
    assert git.is_file()
    env = new_profiles(work, os.environ)
    env |= {'PATH': os.pathsep.join((str(git_directory), env['PATH'])), 'GIT_ALLOW_PROTOCOL': 'https',
            'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_TERMINAL_PROMPT': '0',
            'GCM_INTERACTIVE': 'Never', 'GIT_CONFIG_COUNT': '3', 'GIT_CONFIG_KEY_0': 'credential.helper',
            'GIT_CONFIG_VALUE_0': '', 'GIT_CONFIG_KEY_1': 'core.autocrlf', 'GIT_CONFIG_VALUE_1': 'true',
            'GIT_CONFIG_KEY_2': 'core.eol', 'GIT_CONFIG_VALUE_2': 'crlf', 'OPENAI_BASE_URL': 'http://127.0.0.1:1/v1',
            'ANTHROPIC_BASE_URL': 'http://127.0.0.1:1', 'DISABLE_TELEMETRY': '1', 'DISABLE_AUTOUPDATER': '1',
            'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1'}
    assert command('Git CRLF policy', [git, 'config', '--type=bool', '--get', 'core.autocrlf'], workspace, env).strip() == b'true'
    return install_public(codex, claude, work, workspace, git, env, revision)


def launch(codex, claude, revision):
    from windows_temporary_account import fixture, guest_directories, require_hosted_fixture, run_on_desktop, temporary_account

    require_hosted_fixture()
    runner = Path(os.environ['RUNNER_TEMP']).resolve(strict=True)
    binaries = [item.resolve(strict=True) for item in (codex, claude)]
    if not all(path.is_relative_to(runner) and path.suffix.lower() == '.exe' for path in binaries):
        raise ValueError('Native executables must be staged inside the disposable runner.')
    with temporary_account() as account, guest_directories(account[2]) as (root, env):
        with fixture.fixture_desktop(account[2]) as desktop:
            path = root / 'result.txt'
            args = ['--guest', '--report', str(path), '--revision', revision,
                    '--codex', str(binaries[0]), '--claude', str(binaries[1])]
            status = run_on_desktop(account, Path(__file__).resolve(), args, env, desktop, deadline_ms=420_000)
            if path.is_file():
                print(path.read_text(encoding='utf-8'), end='')
            if status or not path.is_file():
                raise RuntimeError(f'The disposable marketplace fixture did not pass (exit 0x{status:08x}).')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--codex', required=True, type=Path)
    parser.add_argument('--claude', required=True, type=Path)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--guest', action='store_true')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    assert len(args.revision) == 40 and all(letter in '0123456789abcdef' for letter in args.revision)
    if not args.guest:
        launch(args.codex, args.claude, args.revision)
        return
    from contextlib import redirect_stdout

    root = Path(os.environ['CLAUDEXX_HOSTED_FIXTURE_ROOT']).resolve(strict=True)
    if args.report != root / 'result.txt' or Path(os.environ['CODEX_HOME']) != root / 'codex':
        raise ValueError('The guest account requires its assigned disposable fixtures.')
    with args.report.open('x', encoding='utf-8', buffering=1) as report, redirect_stdout(report):
        try:
            print(json.dumps(install(args.codex, args.claude, root, args.revision)), flush=True)
        except (RuntimeError, ValueError, OSError, AssertionError, subprocess.SubprocessError) as error:
            print(f'The marketplace verification stopped ({type(error).__name__}).', flush=True)
            if isinstance(error, RuntimeError):
                print(str(error), flush=True)
            raise SystemExit(1) from None


if __name__ == '__main__':
    main()
