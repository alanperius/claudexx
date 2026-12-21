"""Compare Windows marketplace caches with the known beta.5 ZIP under forced Git CRLF."""

import argparse
import hashlib
import json
import ntpath
import os
import platform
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
TRACE_LIMIT = 64 * 1024
PATH_ENV = {
    'GIT_COMMON_DIR', 'GIT_CONFIG_GLOBAL', 'GIT_DIR', 'GIT_EXEC_PATH', 'GIT_INDEX_FILE',
    'GIT_WORK_TREE', 'HOME', 'TEMP', 'TMP', 'USERPROFILE',
}
TRACE_ENV = sorted(PATH_ENV | {
    'GIT_ALLOW_PROTOCOL', 'GIT_CONFIG_COUNT', 'GIT_CONFIG_NOSYSTEM', 'GIT_CONFIG_VALUE_0',
    'GIT_PROTOCOL_FROM_USER', 'GIT_TERMINAL_PROMPT',
})
# Prefixes of public Git for Windows 2.56.1.windows.2 formats, including those with an errno suffix.
SETUP_ERROR_FORMATS = {
    'could not create leading directories': 'mkdir-parents',
    'could not create work tree dir': 'mkdir-worktree',
    'failed to create directory': 'mkdir-directory',
    'cannot mkdir': 'mkdir-directory',
    'cannot chdir to': 'change-directory',
    'could not get full path': 'absolute-path',
    'could not encode path': 'encode-path',
    'cannot stat template': 'template-stat',
    'cannot opendir': 'template-open',
    'templates not found': 'template-missing',
    'not copying templates': 'template-not-copied',
    'unable to write parameters to config file': 'config-write',
    'unable to set up work tree': 'worktree-config',
    'invalid config format': 'config-format',
    'bad config line': 'config-parse',
    'bogus config parameter': 'config-parameter',
    'missing environment variable': 'config-env-reference',
    'unable to initialize winsock subsystem': 'winsock-init',
}
CLONE_OPTIONS = {
    '--depth', '--filter', '--single-branch', '--no-single-branch', '--recurse-submodules',
    '--shallow-submodules', '--no-checkout', '--no-tags', '--origin', '--no-local', '--sparse', '--config',
}
TRACE_ERRORS = {
    'could not read username': 'authentication',
    'could not resolve': 'dns',
    'ssl certificate': 'tls',
    'unable to get local issuer certificate': 'tls',
    'remote branch': 'ref',
    'remote ref': 'ref',
    'filename too long': 'path-length',
    'dubious ownership': 'ownership',
    'permission denied': 'permission',
    'access is denied': 'permission',
    "transport 'https' not allowed": 'transport',
    'not a git repository': 'repository',
    'already exists and is not an empty directory': 'destination',
}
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


def trace_environment(root_events, expected):
    report = {}
    for key in TRACE_ENV:
        values = [event.get('value') for event in root_events if event.get('event') == 'def_param'
                  and event.get('scope') == 'command' and event.get('param') == key]
        if not values:
            report[key] = 'not-observed'
        elif len(values) != 1 or not isinstance(values[0], str):
            report[key] = 'inconclusive'
        elif key not in expected:
            report[key] = 'unexpected'
        else:
            actual, baseline = values[0], expected[key]
            if key in PATH_ENV and actual and baseline:
                actual, baseline = ntpath.normcase(ntpath.normpath(actual)), ntpath.normcase(ntpath.normpath(baseline))
            report[key] = 'expected' if actual == baseline else 'different'
    return report


def trace_summary(path, *, expected_env=None, executable_paths=None):
    try:
        with path.open('rb') as trace:
            data = trace.read(TRACE_LIMIT + 1)
    except FileNotFoundError:
        return {'capture': 'absent'}
    except OSError:
        return {'capture': 'unreadable'}
    if len(data) > TRACE_LIMIT:
        return {'capture': 'oversize'}
    if not data:
        return {'capture': 'empty'}
    try:
        events = [json.loads(line) for line in data.splitlines()]
    except (ValueError, RecursionError):
        return {'capture': 'malformed'}
    if any(not isinstance(event, dict) for event in events):
        return {'capture': 'malformed'}
    clones = {event['sid'] for event in events if event.get('event') == 'cmd_name'
              and event.get('name') == 'clone' and isinstance(event.get('sid'), str) and event['sid']}
    related = [event for event in events if isinstance(event.get('sid'), str)
               and any(event['sid'] == sid or event['sid'].startswith(sid + '/') for sid in clones)]
    root_events = [event for event in related if event.get('sid') in clones]
    arguments = [argv for event in root_events if event.get('event') == 'start'
                 and isinstance(argv := event.get('argv'), list)]
    if executable_paths is not None and len(clones) == 1:
        paths = [event.get('path') for event in root_events if event.get('event') == 'cmd_path']
        if len(paths) == 1 and isinstance(paths[0], str) and ntpath.isabs(paths[0]):
            executable_paths.append(ntpath.normcase(ntpath.normpath(paths[0])))
    exits = sorted({event['code'] for event in related if event.get('sid') in clones
                    and event.get('event') == 'exit' and type(event.get('code')) is int
                    and 0 <= event['code'] <= 255})
    error_events = [event for event in related if event.get('event') == 'error']
    messages = [event['msg'].lower() for event in error_events if isinstance(event.get('msg'), str)]
    errors = {category for message in messages for marker, category in TRACE_ERRORS.items() if marker in message}
    setup_errors = set()
    for event in root_events:
        if event.get('event') != 'error':
            continue
        error_format = event.get('fmt')
        if isinstance(error_format, str):
            setup_errors.update(label for prefix, label in SETUP_ERROR_FORMATS.items()
                                if error_format.startswith(prefix))
        if event.get('fmt') == 'missing config value %s' and event.get('msg') == 'missing config value GIT_CONFIG_VALUE_0':
            errors.add('missing-empty-credential-helper-override')
        if event.get('fmt') == 'unable to parse command-line config':
            errors.add('command-line-config-invalid')
    options = sorted({option for argv in arguments for arg in argv if isinstance(arg, str)
                      and (option := arg.split('=', 1)[0]) in CLONE_OPTIONS})
    destination_lengths = {len(argv[-1]) for argv in arguments if len(argv) > 2 and argv[-2] == REPOSITORY
                           and isinstance(argv[-1], str) and not argv[-1].startswith('-')}
    child_names = {event['name'] for event in related if event.get('event') == 'cmd_name'
                   and isinstance(event.get('name'), str)}
    report = {
        'capture': 'read', 'clone': bool(clones), 'clone_exit_codes': exits, 'clone_options': options,
        'clone_error_seen': bool(error_events), 'clone_error_categories': sorted(errors),
        'https_helper_requested': any(event.get('event') == 'child_start' and event.get('child_class') == 'remote-https'
                                      for event in related),
        'remote_curl_seen': 'remote-curl' in child_names, 'index_pack_seen': 'index-pack' in child_names,
        'destination_arg_chars': sorted(destination_lengths),
        'clone_url': any(REPOSITORY in argv for argv in arguments),
        'clone_url_includes_fragment': any(f'{REPOSITORY}#{BRANCH}' in argv for argv in arguments),
        'clone_branch_arg': any(f'--branch={BRANCH}' in argv
                                or any(arg in ('--branch', '-b') and argv[index + 1] == BRANCH
                                       for index, arg in enumerate(argv[:-1])) for argv in arguments),
    }
    if expected_env is not None:
        report['clone_setup_error_categories'] = sorted(setup_errors)
        report['clone_environment'] = trace_environment(root_events, expected_env) if len(clones) == 1 else None
    return report


def claude_https_trial(claude, git, work, workspace, env, revision, *, file_config):
    variant = 'file' if file_config else 'environment'
    root = work / ('claude config trial' if file_config else 'claude pinned trial')
    cli_env = new_profiles(root, {**env, 'GIT_ALLOW_PROTOCOL': 'https:file', 'LC_ALL': 'C', 'LANG': 'C'})
    if file_config:
        del cli_env['GIT_CONFIG_COUNT']
        for index in range(3):
            del cli_env[f'GIT_CONFIG_KEY_{index}']
            del cli_env[f'GIT_CONFIG_VALUE_{index}']
        config = root / 'git.config'
        with config.open('x', encoding='ascii', newline='\n') as file:
            file.write('[credential]\n    helper =\n[core]\n    autocrlf = true\n    eol = crlf\n')
        cli_env['GIT_CONFIG_GLOBAL'] = str(config)
    for key, expected in (('credential.helper', b''), ('core.autocrlf', b'true'), ('core.eol', b'crlf')):
        value = command(f'Git {variant} config policy', [git, 'config', '--get-all', key], workspace, cli_env)
        if value.splitlines() != [expected]:
            raise RuntimeError('The manual and Claude clone require the expected anonymous Git policy.')
    trace_env = {**cli_env, 'GIT_TRACE2_ENV_VARS': ','.join(TRACE_ENV)}
    checkout = root / 'manual-checkout'
    manual_trace = root / 'manual.trace'
    command(f'Git {variant} manual clone', [git, 'clone', '--depth', '1', '--no-local', '--branch', BRANCH,
                                          REPOSITORY, checkout], workspace,
            {**trace_env, 'GIT_TRACE2_EVENT': str(manual_trace)})
    manual_paths = []
    manual = trace_summary(manual_trace, expected_env=cli_env, executable_paths=manual_paths)
    if (manual.get('clone_exit_codes') != [0] or not manual.get('clone_branch_arg') or not manual.get('clone_url')):
        raise RuntimeError('The manual clone lacked the expected Trace2 positive control.')
    if (manual.get('clone_environment') or {}).get('GIT_CONFIG_NOSYSTEM') != 'expected':
        raise RuntimeError('The manual clone lacked the expected Trace2 environment control.')
    assert command('Manual clone revision', [git, 'rev-parse', 'HEAD'], checkout, cli_env).strip() == revision.encode('ascii')
    assert verify_package(checkout / 'plugins/claudexx') == DIGEST
    trace = root / 'add.trace'
    source = f'{REPOSITORY}#{BRANCH}'
    added = command(f'Claude {variant} HTTPS catalog', [claude, 'plugin', 'marketplace', 'add', source],
                    workspace, {**trace_env, 'GIT_TRACE2_EVENT': str(trace)}, optional=True, limit=45)
    claude_paths = []
    git_trace = trace_summary(trace, expected_env=cli_env, executable_paths=claude_paths)
    executable = 'not-observed'
    if claude_paths and manual_paths:
        executable = 'same-normalized-spelling' if claude_paths == manual_paths else 'different-normalized-spelling'
    result = {'git_trace': git_trace, 'manual_git_trace': manual, 'git_executable': executable,
              'status': 'catalog-failed',
              'config_path_chars': len(cli_env['CLAUDE_CONFIG_DIR'])}
    if added is None:
        return result
    catalog = 'claudexx-marketplace'
    installed = command(f'Claude {variant} HTTPS install', [claude, 'plugin', 'install', f'claudexx@{catalog}'],
                        workspace, cli_env, optional=True, limit=45)
    result['status'] = installed_status(installed, cli_env, 'CLAUDE_CONFIG_DIR', catalog)
    if result['status'] == 'exact-cache':
        result['status'] = 'exact-cache-ref-unverified'
        installed_repo = Path(cli_env['CLAUDE_CONFIG_DIR']) / 'plugins' / 'marketplaces' / catalog
        if (installed_repo / '.git').is_dir():
            head = command('Claude marketplace checkout revision', [git, 'rev-parse', 'HEAD'], installed_repo,
                           cli_env, optional=True)
            if head is not None:
                result['status'] = ('exact-cache-and-revision' if head.strip() == revision.encode('ascii')
                                    else 'cache-revision-differs')
    return result


def install_public(codex, claude, work, workspace, git, env, revision):
    def public_head():
        result = command('Public Git branch check', [git, 'ls-remote', '--exit-code', '--symref', REPOSITORY,
                                                    'HEAD', f'refs/heads/{BRANCH}'], workspace, env)
        assert set(result.splitlines()) == {
            f'ref: refs/heads/{BRANCH}\tHEAD'.encode('ascii'), f'{revision}\tHEAD'.encode('ascii'),
            f'{revision}\trefs/heads/{BRANCH}'.encode('ascii'),
        }

    public_head()
    assert command('Codex version', [codex, '--version'], workspace, env).strip() in (b'0.178.0', b'codex-cli 0.178.0')
    assert command('Claude version', [claude, '--version'], workspace, env).strip() in (b'2.1.347', b'2.1.347 (Claude Code)')
    command('Codex direct HTTPS catalog', [codex, 'plugin', 'marketplace', 'add', REPOSITORY, '--ref', BRANCH],
            workspace, env)
    command('Codex direct HTTPS install', [codex, 'plugin', 'add', 'claudexx@claudexx-local'], workspace, env)
    assert verify_package(installed_package(env, 'CODEX_HOME', 'claudexx-local')) == DIGEST

    checkout = work / 'direct-checkout'
    control_trace = work / 'git-control.trace'
    command('Git checkout of the exact HTTPS ref', [git, 'clone', '--quiet', '--single-branch', '--depth', '1',
                                                  '--no-tags', '--branch', BRANCH, REPOSITORY, checkout], workspace,
            {**env, 'GIT_TRACE2_EVENT': str(control_trace)})
    control = trace_summary(control_trace)
    if not (control.get('clone_url') and control.get('clone_branch_arg') and control.get('clone_exit_codes') == [0]):
        raise RuntimeError('The explicit Git clone did not produce the expected Trace2 control.')
    # Reverse trial order across the two native architectures.
    order = (False, True) if platform.machine().lower() == 'arm64' else (True, False)
    trials = {('file' if file_config else 'environment'): claude_https_trial(claude, git, work, workspace, env, revision,
                                                                            file_config=file_config)
              for file_config in order}
    assert command('Verified catalog commit', [git, 'rev-parse', 'HEAD'], checkout, env).strip().decode('ascii') == revision
    assert command('Git launcher mode', [git, 'ls-tree', 'HEAD', '--', 'plugins/claudexx/bin/codexp'],
                   checkout, env).startswith(b'100755 blob ')
    assert verify_package(checkout / 'plugins/claudexx') == DIGEST
    verified_env = new_profiles(work / 'verified local profiles', {**env, 'GIT_ALLOW_PROTOCOL': 'file'})
    for label, binary, home, catalog, action in marketplace(codex, claude):
        command(f'{label} verified local catalog', [binary, 'plugin', 'marketplace', 'add', checkout], workspace, verified_env)
        command(f'{label} verified local install', [binary, 'plugin', action, f'claudexx@{catalog}'], workspace, verified_env)
        assert verify_package(installed_package(verified_env, home, catalog)) == DIGEST
    public_head()
    return {'version': VERSION, 'auto_crlf': True, 'codex_direct_https': 'exact-cache',
            'claude_direct_https': trials, 'git_trace_control': control,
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
