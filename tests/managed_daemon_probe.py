"""Verify official managed-daemon lifecycle and local attachment with no prompts."""

import json
import os
from pathlib import Path
import platform
import subprocess
import sys

from codexp_cli.codexp import AppServer
from codexp_cli.history import TransferError
from codexp_cli.transport import daemon_socket


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def main(root):
    root = root.resolve(strict=True)
    if sys.platform == 'darwin':
        fixture_parent = Path('/private/tmp')
        binary = root / 'native/bin/codex'
        architectures = {'arm64'}
    else:
        require(sys.platform == 'linux' and os.geteuid() == 1000, 'Expected the unprivileged Linux container user.')
        fixture_parent = Path('/fixture')
        binary = Path('/native/bin/codex')
        architectures = {'aarch64', 'x86_64'}
    require(root.parent == fixture_parent and root.name.startswith('cx-mgr.'),
            'The managed-daemon test requires the dedicated temporary root.')
    require(platform.machine() in architectures and root / 'home' == Path.home(),
            'Unexpected architecture or fixture home.')
    home = root / 'codex'
    workspace = root / 'workspace'
    require(home == Path(os.environ['CODEX_HOME']) and not list(home.iterdir()), 'The fixture home must start empty.')
    require(binary.is_file() and binary.resolve(strict=True) == binary, 'Expected one pinned native binary.')
    env = {**os.environ, 'OPENAI_BASE_URL': 'http://127.0.0.1:1/v1', 'GIT_ALLOW_PROTOCOL': 'file'}
    (home / 'config.toml').write_text('''model = "fixture"
model_provider = "fixture"
[analytics]
enabled = false
[feedback]
enabled = false
[model_providers.fixture]
name = "Fixture"
base_url = "http://127.0.0.1:1/v1"
wire_api = "responses"
requires_openai_auth = false
''', encoding='utf-8')
    state = home / 'app-server-daemon'
    state.mkdir(mode=0o700)
    settings = {'remoteControlEnabled': False, 'shutdownGraceSeconds': 1, 'updater': {'autoUpdateEnabled': False}}
    (state / 'settings.json').write_text(json.dumps(settings), encoding='utf-8')

    def command(action):
        return subprocess.run([binary, 'app-server', 'daemon', action], check=False, env=env, cwd=workspace,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=35)

    def lifecycle(action):
        response = command(action)
        labels = {b'no such file or directory': 'missing file', b'operation not permitted': 'permission',
                  b'no complete local package': 'package unavailable', b'address already in use': 'socket collision'}
        error = response.stderr.lower()
        reason = next((category for marker, category in labels.items() if marker in error), 'unclassified')
        require(response.returncode == 0, f'The managed daemon {action} command failed ({reason}).')
        result = json.loads(response.stdout)
        require(Path(result['managedCodexPath']).is_relative_to(home), 'The managed package was selected outside the fixture home.')
        return result

    require(daemon_socket(home) is None, 'The fixture unexpectedly has a pre-existing endpoint.')
    try:
        started = lifecycle('start')
        require(started['status'] == 'started' and started['appServerVersion'] == '0.178.0',
                'The fixture did not start the pinned managed server.')
        version = lifecycle('version')
        require(version['status'] == 'running' and version['appServerVersion'] == '0.178.0',
                'The active managed daemon did not report the pinned version.')
        endpoint = daemon_socket(home)
        require(endpoint is not None and endpoint == Path(version['socketPath']).resolve(strict=True),
                'Claudexx did not resolve the reported managed daemon endpoint.')
        with AppServer(str(binary), workspace, env, use_daemon=True) as server:
            require(server.web_socket is not None, 'Claudexx did not attach to the managed endpoint.')
            require(server.request('thread/list', {'limit': 1})['data'] == [], 'The clean fixture has unexpected sessions.')
    except BaseException:
        try:
            lifecycle('stop')
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired):
            print('The disposable runner will clean up the fixture daemon.', file=sys.stderr)
        raise
    stopped = lifecycle('stop')
    require(stopped['status'] in {'stopped', 'notRunning'}, 'The dedicated daemon did not stop.')
    require(command('version').returncode != 0 and not endpoint.exists(),
            'The managed endpoint remains available after stop.')
    print('Official managed Codex 0.178.0 started, accepted the Claudexx connection, and stopped; zero prompts.')


if __name__ == '__main__':
    try:
        main(Path(sys.argv[1]))
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
    except (OSError, KeyError, ValueError, subprocess.TimeoutExpired, TransferError) as error:
        print(f'The managed daemon test could not complete ({type(error).__name__}).', file=sys.stderr)
        raise SystemExit(1) from None
