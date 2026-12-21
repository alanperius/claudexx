"""Run the pinned process-identity probe with and without fixture sandboxing."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import signal
import stat
import subprocess
import sys
import tempfile


OUTCOME = re.compile(r'child=(active|ended|ended-during-query) query=(identity-verified|not-attempted|'
                     r'(?:spawn|wait|read|ps-cleanup)-(?:eperm|enoent|eio|eacces|einval|other)|exit-[1-9][0-9]{0,2}|'
                     r'abnormal-status|unexpected-result) cleanup=reaped')
PREFLIGHT_OUTPUT = 'ARM64 sandbox passed executable and external connection denials with working loopback.'


def require(condition, label):
    if not condition:
        raise ValueError(label)


def run(argv, root, env):
    with tempfile.TemporaryFile(dir=root) as stdout, tempfile.TemporaryFile(dir=root) as stderr:
        owned = subprocess.Popen(argv, cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=stdout,
                                 stderr=stderr, start_new_session=True, close_fds=True)
        try:
            status = owned.wait(timeout=5)
        except BaseException as primary:
            try:
                if os.getsid(owned.pid) == os.getpgid(owned.pid) == owned.pid:
                    os.killpg(owned.pid, signal.SIGKILL)
                else:
                    owned.kill()
            except ProcessLookupError:
                pass
            try:
                owned.wait(timeout=3)
            except subprocess.TimeoutExpired:
                raise ValueError('fixture-deadline-unreaped') from primary
            if isinstance(primary, subprocess.TimeoutExpired):
                raise ValueError('fixture-deadline') from primary
            raise
        stdout.seek(0)
        status_text = stdout.read(1025)
        require(len(status_text) <= 1024, 'fixture-report-limit')
        require(status == 0, 'fixture-command-exit')
        stderr.seek(0)
        require(not stderr.read(1), 'fixture-unexpected-stderr')
        return status_text.decode('ascii').strip()


def verify(binary, digest):
    status = binary.lstat()
    require(stat.S_ISREG(status.st_mode) and status.st_uid == os.getuid() and
            status.st_mode & 0o7777 == 0o700, 'fixture-binary-mode')
    require(hashlib.sha256(binary.read_bytes()).hexdigest() == digest, 'fixture-binary-sha')


def main(source, digest):
    require(sys.platform == 'darwin' and platform.machine() == 'arm64' and os.geteuid() == os.getuid() != 0,
            'fixture-host')
    version = run(('/usr/bin/sw_vers', '-productVersion'), source, {'PATH': '/usr/bin:/bin'})
    require(re.fullmatch(r'26\.[0-9]+(?:\.[0-9]+)?', version), 'fixture-os-version')
    binary = source / 'probe'
    verify(binary, digest)
    with tempfile.TemporaryDirectory(prefix='cx-mac-identity.', dir='/private/tmp') as directory:
        root = Path(directory)
        require(root.resolve(strict=True) == root and root.stat().st_mode & 0o7777 == 0o700, 'fixture-root')
        home = root / 'home'
        home.mkdir(mode=0o700)
        env = {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'TMPDIR': str(root)}
        policy = root / 'fixture.sb'
        canary = root / 'rejected-clipboard-executable'
        canary.write_text('#!/bin/sh\nexit 0\n', encoding='ascii')
        canary.chmod(0o700)
        template = (source / 'network-and-clipboard.sb.in').read_text(encoding='ascii')
        require(template.count('@CANARY@') == 1, 'fixture-policy-template')
        policy.write_text(template.replace('@CANARY@', str(canary)), encoding='ascii')
        sandbox = ('/usr/bin/sandbox-exec', '-f', policy)
        preflight = run((*sandbox, sys.executable, '-IB', source / 'preflight.py', canary), root, env)
        require(preflight == PREFLIGHT_OUTPUT, 'fixture-sandbox-preflight')
        normal = run((binary, 'active'), root, env)
        require(normal == 'child=active query=identity-verified cleanup=reaped', 'fixture-control')
        ended = run((binary, 'ended'), root, env)
        require(ended == 'child=ended query=not-attempted cleanup=reaped', 'fixture-ended-control')
        restricted = run((*sandbox, binary, 'active'), root, env)
        match = OUTCOME.fullmatch(restricted)
        require(match and match[1] == 'active' and match[2] != 'not-attempted' and
                not match[2].startswith('ps-cleanup-'), 'fixture-policy-outcome')
        report = {'macos': version, 'arch': 'arm64', 'sandbox_preflight': True, 'normal': 'identity-verified',
                  'ended': 'not-attempted', 'under_policy': match[2], 'child_cleanup': 'reaped'}
    require(not root.exists(), 'fixture-cleanup')
    print(json.dumps({**report, 'scratch_removed': True}, sort_keys=True))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('sha256')
    args = parser.parse_args()
    try:
        main(Path(__file__).resolve().parent, args.sha256)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        label = str(error)
        print(label if label.startswith('fixture-') and label.replace('-', '').isalnum() else 'fixture-error',
              file=sys.stderr)
        raise SystemExit(1) from None
