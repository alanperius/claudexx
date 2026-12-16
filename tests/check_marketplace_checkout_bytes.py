"""Check Git's Windows newline conversion without changing runner Git configuration."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
BEFORE = '339056d95409b9cc5b45125be5dcf6890c9bc865'
AFTER = '690c03baeb253d0cdeb06b3a61ec04da0d7b9bee'


def run(command, cwd, *, expect=0, env=None):
    completed = subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=60, env=env)
    if completed.returncode != expect:
        raise RuntimeError(f'The {command[0]} fixture command returned {completed.returncode}.')
    return completed


def checkout(destination, revision, autocrlf):
    run(['git', 'clone', '--quiet', '--no-checkout', '--no-hardlinks', str(ROOT), str(destination)], ROOT)
    run(['git', '-c', f'core.autocrlf={autocrlf}', '-c', 'core.eol=crlf', 'checkout', '--quiet', '--detach', revision], destination)
    assert run(['git', 'rev-parse', 'HEAD'], destination).stdout.decode().strip() == revision


def build(root, destination):
    run([sys.executable, '-I', '-B', 'tools/build_plugin.py', str(destination)], root)


def releases():
    assert run(['git', 'rev-parse', f'{AFTER}^{{tree}}'], ROOT).stdout.decode().strip() == 'd0a0171e90c9ef2b8aa10f3594dc50a991f92436'
    with tempfile.TemporaryDirectory(prefix='cx-marketplace-newlines-') as name:
        scratch = Path(name).resolve(strict=True)
        canonical, before, after = (scratch / part for part in ('canonical', 'before', 'after'))
        checkout(canonical, BEFORE, 'false')
        checkout(before, BEFORE, 'true')
        checkout(after, AFTER, 'true')
        packages = {path: scratch / (path.name + '.zip') for path in (canonical, before, after)}
        for path, package in packages.items():
            build(path, package)
        assert packages[canonical].read_bytes() == packages[after].read_bytes()
        assert packages[before].read_bytes() != packages[after].read_bytes()
        with zipfile.ZipFile(packages[canonical]) as archive:
            assert len(archive.namelist()) == 32 and archive.testzip() is None
            members = [Path('plugins/claudexx') / member for member in archive.namelist()]
        members.extend((Path('LICENSE'), Path('.claude-plugin/marketplace.json'), Path('.agents/plugins/marketplace.json')))
        converted = []
        for relative in members:
            expected = (canonical / relative).read_bytes()
            previous = (before / relative).read_bytes()
            assert (after / relative).read_bytes() == expected
            if previous != expected:
                assert previous.replace(b'\r\n', b'\n') == expected
                converted.append(relative)
        launcher = Path('plugins/claudexx/bin/codexp')
        assert launcher in converted
        # This command imports repository data only; the working tree is disposable.
        check = [sys.executable, '-B', 'tools/check_distribution.py', '--committed']
        check_env = {**os.environ, "PYTHONPATH": str(after / "plugins/claudexx")}
        run(check, after, env=check_env)
        path = after / launcher
        original = path.read_bytes()
        try:
            path.write_bytes(original.replace(b'\n', b'\r\n'))
            error = run(check, after, expect=1, env=check_env).stderr
            assert b'Distribution checkout differs from the committed file' in error
        finally:
            path.write_bytes(original)
        assert path.read_bytes() == original
        run(check, after, env=check_env)
        print(json.dumps({'converted_before': len(converted), 'converted_after': 0, 'package_members': 32,
                          'zip_matches_canonical': True, 'new_guard_rejects_modified_launcher': True}), flush=True)


if __name__ == '__main__':
    releases()
