"""Compare archive encodings using exact Git blobs and the existing package builder."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import stat
import subprocess
import sys
import tempfile
import zipfile
import zlib


CANDIDATES = {
    'draft_beta6': ('339056d95409b9cc5b45125be5dcf6890c9bc865', '9717e47c49738ba2f5e047b989e1f528b725057b'),
    'phase4_lab': ('67525f8c2a8adc7484543434946884ea34e5d9eb', '4cf470a43e64b3d4579215cfeb4f9e9b39d3da2a'),
}
INCLUDE = ('tools/build_plugin.py', 'tools/check_distribution.py', 'LICENSE', '.agents', '.claude-plugin', 'plugins/claudexx')
ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, stdin=subprocess.DEVNULL)


def export(revision, expected_tree, directory):
    assert git('rev-parse', f'{revision}^{{tree}}').decode().strip() == expected_tree
    path = directory.parent / (directory.name + '.git.zip')
    # Package exact tracked bytes regardless of the diagnostic checkout's newline setting.
    path.write_bytes(git('-c', 'core.autocrlf=false', '-c', 'core.eol=lf',
                         'archive', '--format=zip', revision, *INCLUDE))
    with zipfile.ZipFile(path) as archive:
        names = set()
        for info in archive.infolist():
            name = PurePosixPath(info.filename)
            assert not name.is_absolute() and '..' not in name.parts
            assert not any(':' in part or '\\' in part for part in name.parts)
            key = info.filename.casefold()
            assert key not in names and not stat.S_ISLNK(info.external_attr >> 16)
            names.add(key)
        archive.extractall(directory)
    files = set()
    for entry in git('ls-tree', '-r', '-z', revision, '--', *INCLUDE).split(b'\0'):
        if not entry:
            continue
        metadata, raw_path = entry.split(b'\t', 1)
        mode, kind, expected = metadata.split()
        assert mode in (b'100644', b'100755') and kind == b'blob'
        relative = PurePosixPath(raw_path.decode('utf-8'))
        data = (directory / relative).read_bytes()
        header = f'blob {len(data)}\0'.encode('ascii')
        assert hashlib.sha1(header + data).hexdigest().encode('ascii') == expected, str(relative)
        files.add(relative.as_posix())
    assert {file.relative_to(directory).as_posix() for file in directory.rglob('*') if file.is_file()} == files


def archive_manifest(path):
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
        members = archive.infolist()
        assert len(members) == len({info.filename for info in members}) == 32
        return [(info.filename, info.date_time, info.create_system, info.external_attr,
                 hashlib.sha256(archive.read(info)).hexdigest()) for info in members]


def store_uncompressed(source, destination):
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(destination, 'x') as stored:
        for info in original.infolist():
            member = zipfile.ZipInfo(info.filename, info.date_time)
            member.create_system = info.create_system
            member.external_attr = info.external_attr
            stored.writestr(member, original.read(info), compress_type=zipfile.ZIP_STORED)


def measure(name, commit, tree, root):
    subset = root / name
    export(commit, tree, subset)
    built = root / (name + '.zip')
    alternative = root / (name + '.stored.zip')
    subprocess.run([sys.executable, '-I', '-B', str(subset / 'tools/build_plugin.py'), str(built)],
                   cwd=subset, stdin=subprocess.DEVNULL, check=True)
    subprocess.run([sys.executable, '-B', 'tools/check_distribution.py'], cwd=subset,
                   env={'PATH': str(Path(sys.executable).parent), 'PYTHONPATH': str(subset / 'plugins/claudexx'),
                        **({'SystemRoot': os.environ['SystemRoot']} if sys.platform == 'win32' else {})},
                   stdin=subprocess.DEVNULL, check=True)
    store_uncompressed(built, alternative)
    manifest = archive_manifest(built)
    assert archive_manifest(alternative) == manifest
    print(json.dumps({'candidate': name, 'commit': commit, 'tree': tree, 'platform': sys.platform,
                      'architecture': platform.machine().lower(), 'python': platform.python_version(),
                      'zlib': zlib.ZLIB_RUNTIME_VERSION, 'members': len(manifest),
                      'manifest_sha256': hashlib.sha256(json.dumps(manifest, separators=(',', ':')).encode()).hexdigest(),
                      'deflated_sha256': hashlib.sha256(built.read_bytes()).hexdigest(), 'deflated_bytes': built.stat().st_size,
                      'stored_sha256': hashlib.sha256(alternative.read_bytes()).hexdigest(),
                      'stored_bytes': alternative.stat().st_size}), flush=True)


def main(expected):
    observed = platform.machine().lower()
    assert observed == expected, f'Unexpected architecture: {observed}'
    with tempfile.TemporaryDirectory(prefix='cx-package-toolchains-') as name:
        root = Path(name).resolve(strict=True)
        for candidate, (commit, tree) in CANDIDATES.items():
            measure(candidate, commit, tree, root)


if __name__ == '__main__':
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument('--architecture', required=True)
    main(options.parse_args().architecture)
