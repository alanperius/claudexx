"""Install the verified package in a disposable Windows account with Git CRLF enabled."""

import argparse
from contextlib import contextmanager
from functools import partial
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread

from codexp_cli.package_files import PLUGIN, read_member


ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = 'https://github.com/alanperius/claudexx.git'
BRANCH = 'ci/windows-marketplace-qualification'
VERSION = '0.3.0-beta.6'
DIGEST = '5c612b1b29088734f2586a3d35ed54e71852e6912d9f902027ed030ccd5739a6'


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
    source = ROOT / 'plugins' / 'claudexx'
    expected = {part.as_posix(): read_member(source, part) for part in PLUGIN}
    installed = {file.relative_to(directory).as_posix(): read_member(directory, file.relative_to(directory))
                 for file in directory.rglob('*') if file.is_file() or file.is_symlink()}
    if installed != expected:
        shared = installed.keys() & expected.keys()
        changed = [name for name in shared if installed[name] != expected[name]]
        newlines = sum(installed[name].replace(b'\r\n', b'\n') == expected[name] for name in changed)
        print(f'Cache differs: missing={len(expected.keys() - installed.keys())} extra={len(installed.keys() - expected.keys())} '
              f'changed={len(changed)} line_endings_only={newlines}.', flush=True)
        raise RuntimeError('The installed files differ from the official package.')
    content_hash = hashlib.sha256()
    for name in sorted(installed):
        content_hash.update(name.encode() + b'\x00' + hashlib.sha256(installed[name]).digest())
    assert len(installed) == 32 and content_hash.hexdigest() == DIGEST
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

    # An environment override applies only to these disposable Git processes.
    scoped_env = new_profiles(work / 'scoped newline profiles',
                              {**env, 'GIT_CONFIG_VALUE_1': 'false', 'GIT_CONFIG_VALUE_2': 'lf'})
    assert command('Scoped Git CRLF policy', [git, 'config', '--type=bool', '--get', 'core.autocrlf'],
                   workspace, scoped_env).strip() == b'false'
    added = command('Codex direct HTTPS catalog with scoped LF',
                    [codex, 'plugin', 'marketplace', 'add', REPOSITORY, '--ref', BRANCH],
                    workspace, scoped_env, optional=True)
    codex_lf = 'catalog-failed'
    if added is not None:
        installed = command('Codex direct HTTPS install with scoped LF',
                            [codex, 'plugin', 'add', 'claudexx@claudexx-local'], workspace, scoped_env, optional=True)
        codex_lf = installed_status(installed, scoped_env, 'CODEX_HOME', 'claudexx-local')
    claude_lf_env = {**scoped_env, 'GIT_ALLOW_PROTOCOL': 'https:file'}
    installed = command('Claude documented one-command install with scoped LF',
                        [claude, 'plugin', 'install', 'claudexx', '--marketplace', source],
                        workspace, claude_lf_env, optional=True)
    claude_lf = installed_status(installed, claude_lf_env, 'CLAUDE_CONFIG_DIR', 'claudexx-marketplace')
    assert command('Original Git CRLF policy preserved', [git, 'config', '--type=bool', '--get', 'core.autocrlf'],
                   workspace, env).strip() == b'true'
    public_head()
    return {'version': VERSION, 'auto_crlf': True, 'direct_https': direct,
            'claude_documented_install': documented, 'scoped_lf_direct': {'Codex': codex_lf, 'Claude': claude_lf},
            'verified_anonymous_https_checkout_with_local_catalogs': ['Codex', 'Claude'],
            'package_members_per_cli': 32, 'sha256_inventory': DIGEST, 'prompts_submitted': 0}


def new_profiles(root, base):
    paths = {key: root / name for key, name in (('USERPROFILE', 'home'), ('APPDATA', 'roaming'),
                                                ('LOCALAPPDATA', 'local'), ('CLAUDE_CONFIG_DIR', 'claude'),
                                                ('CODEX_HOME', 'codex'))}
    for path in paths.values():
        path.mkdir(parents=True)
    return {**base, **{key: str(path) for key, path in paths.items()}, 'HOME': str(paths['USERPROFILE'])}


def install(codex, claude, temporary, revision, *, offline_default):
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
    if offline_default:
        market = local_marketplace(temporary, workspace, env)
        mode = 'native-git-with-offline-default-main'
    else:
        return install_public(codex, claude, work, workspace, git, env, revision)
    with market as (repository, branch):
        return install_from_marketplace(claude, codex, work, workspace, env, revision, repository, branch, mode,
                                        offline_default=offline_default)


class QuietMarketplaceHandler(SimpleHTTPRequestHandler):
    def log_message(self, _format, *args):
        pass


@contextmanager
def local_marketplace(temporary, workspace, env):
    public = temporary / 'market-source-http'
    fixture = public / 'market-source.git'
    bundle = temporary / 'market-source.bundle'
    if public.exists() or not bundle.is_file() or bundle.resolve(strict=True) != bundle:
        raise RuntimeError('The test requires its assigned disposable Git bundle.')
    public.mkdir()
    git = Path(env['PATH'].split(os.pathsep)[0]) / 'git.exe'
    file_env = {**env, 'GIT_ALLOW_PROTOCOL': 'file'}
    command('Initialize disposable Git source', [git, 'init', '--bare', '--initial-branch=main', fixture], workspace, file_env)
    command('Load verified fixture into the default branch', [git, '-C', fixture, 'fetch', '--no-tags', bundle,
                                                             f'refs/heads/{BRANCH}:refs/heads/main'], workspace, file_env)
    command('Prepare read-only Git HTTP metadata', [git, '-C', fixture, 'update-server-info', '--force'], workspace, file_env)
    assert (fixture / 'info/refs').is_file()
    env['GIT_ALLOW_PROTOCOL'] = 'http'
    handler = partial(QuietMarketplaceHandler, directory=public)
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}/market-source.git', 'main'
        finally:
            server.shutdown()
            worker.join(timeout=5)
            if worker.is_alive():
                raise RuntimeError('The loopback Git source did not stop.')


def install_from_marketplace(claude, codex, work, workspace, env, revision, repository, branch, mode, *, offline_default):
    git = Path(env['PATH'].split(os.pathsep)[0]) / 'git.exe'
    reference = command('Git branch check', [git, 'ls-remote', '--heads', repository, f'refs/heads/{branch}'], workspace, env)
    assert reference.split(b'\t')[0].decode('ascii') == revision
    codex_version = command('Codex version', [codex, '--version'], workspace, env).strip()
    claude_version = command('Claude version', [claude, '--version'], workspace, env).strip()
    assert codex_version in (b'0.178.0', b'codex-cli 0.178.0')
    assert claude_version in (b'2.1.347', b'2.1.347 (Claude Code)')
    command('Codex marketplace', [codex, 'plugin', 'marketplace', 'add', repository, '--ref', branch], workspace, env)
    command('Codex plugin install', [codex, 'plugin', 'add', 'claudexx@claudexx-local'], workspace, env)
    codex_cache = Path(env['CODEX_HOME']) / 'plugins/cache/claudexx-local/claudexx' / VERSION
    codex_digest = verify_package(codex_cache)

    claude_env = {**env, 'GIT_ALLOW_PROTOCOL': 'http:file' if offline_default else 'https:file'}
    source = f'{repository}#{branch}'
    claude_mode = mode
    first = command('Claude HTTPS marketplace', [claude, 'plugin', 'marketplace', 'add', source], workspace, claude_env, optional=True)
    if first is None:
        checkout = work / 'direct-checkout'
        shallow = [] if offline_default else ['--depth', '1']
        command('Git clone for Claude', [git, 'clone', '--quiet', '--single-branch', *shallow, '--no-tags',
                                       '--branch', branch, repository, str(checkout)], workspace, env)
        commit = command('Claude catalog commit', [git, 'rev-parse', 'HEAD'], checkout, env)
        assert commit.strip().decode('ascii') == revision
        assert verify_package(checkout / 'plugins/claudexx') == DIGEST
        fallback = work / 'claude-local-catalog'
        fallback.mkdir()
        claude_env |= {'CLAUDE_CONFIG_DIR': str(fallback), 'GIT_ALLOW_PROTOCOL': 'file'}
        command('Claude local marketplace', [claude, 'plugin', 'marketplace', 'add', str(checkout)], workspace, claude_env)
        claude_mode = 'local-catalog-from-offline-git' if offline_default else 'local-catalog-from-anonymous-https'
    command('Claude plugin install', [claude, 'plugin', 'install', 'claudexx@claudexx-marketplace'], workspace, claude_env)
    claude_cache = Path(claude_env['CLAUDE_CONFIG_DIR']) / 'plugins/cache/claudexx-marketplace/claudexx' / VERSION
    assert verify_package(claude_cache) == codex_digest
    final = command('Final Git branch check', [git, 'ls-remote', '--heads', repository, f'refs/heads/{branch}'], workspace, env)
    assert final == reference
    return {'version': VERSION, 'auto_crlf': True, 'codex': mode, 'claude': claude_mode,
            'package_members_per_cli': 32, 'sha256_inventory': codex_digest, 'prompts_submitted': 0}


def launch(codex, claude, revision, *, offline_default):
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
            if offline_default:
                bundle = root / 'market-source.bundle'
                subprocess.run(['git', 'bundle', 'create', bundle, f'refs/heads/{BRANCH}'], cwd=ROOT,
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=True)
                args.append('--offline-default')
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
    parser.add_argument('--offline-default', action='store_true')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    assert len(args.revision) == 40 and all(letter in '0123456789abcdef' for letter in args.revision)
    if not args.guest:
        launch(args.codex, args.claude, args.revision, offline_default=args.offline_default)
        return
    from contextlib import redirect_stdout

    root = Path(os.environ['CLAUDEXX_HOSTED_FIXTURE_ROOT']).resolve(strict=True)
    if args.report != root / 'result.txt' or Path(os.environ['CODEX_HOME']) != root / 'codex':
        raise ValueError('The guest account requires its assigned disposable fixtures.')
    with args.report.open('x', encoding='utf-8', buffering=1) as report, redirect_stdout(report):
        try:
            print(json.dumps(install(args.codex, args.claude, root, args.revision, offline_default=args.offline_default)), flush=True)
        except (RuntimeError, ValueError, OSError, AssertionError, subprocess.SubprocessError) as error:
            print(f'The marketplace verification stopped ({type(error).__name__}).', flush=True)
            if isinstance(error, RuntimeError):
                print(str(error), flush=True)
            raise SystemExit(1) from None


if __name__ == '__main__':
    main()
