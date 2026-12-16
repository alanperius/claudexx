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


COMMIT = "dd83beb791282a501a185f4fb1289e848a9722f4"
TREE = "48a948b63b88ae343be03c813f914c511415bb0c"
CANONICAL = "9979617e44641f631a0b849646edfbba89195905a309d517b822d442dc80459d"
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


def measure(root):
    subset = root / 'integrated'
    export(COMMIT, TREE, subset)
    built = root / 'integrated.zip'
    alternative = root / 'integrated.stored.zip'
    subprocess.run([sys.executable, '-I', '-B', str(subset / 'tools/build_plugin.py'), str(built)],
                   cwd=subset, stdin=subprocess.DEVNULL, check=True)
    subprocess.run([sys.executable, '-B', 'tools/check_distribution.py'], cwd=subset,
                   env={'PATH': str(Path(sys.executable).parent), 'PYTHONPATH': str(subset / 'plugins/claudexx'),
                        **({'SystemRoot': os.environ['SystemRoot']} if sys.platform == 'win32' else {})},
                   stdin=subprocess.DEVNULL, check=True)
    store_uncompressed(built, alternative)
    manifest = archive_manifest(built)
    assert archive_manifest(alternative) == manifest
    digest = hashlib.sha256(built.read_bytes()).hexdigest()
    print(json.dumps({'candidate': 'integrated', 'commit': COMMIT, 'tree': TREE, 'platform': sys.platform,
                      'architecture': platform.machine().lower(), 'python': platform.python_version(),
                      'zlib': zlib.ZLIB_RUNTIME_VERSION, 'members': len(manifest),
                      'manifest_sha256': hashlib.sha256(json.dumps(manifest, separators=(',', ':')).encode()).hexdigest(),
                      'deflated_sha256': digest, 'deflated_bytes': built.stat().st_size,
                      'stored_sha256': hashlib.sha256(alternative.read_bytes()).hexdigest(),
                      'stored_bytes': alternative.stat().st_size}), flush=True)


    assert digest == CANONICAL, 'The release ZIP differs from the canonical build.'
    return built


def verify_checkout(root, built):
    fixture_home = root / "git-home"
    fixture_home.mkdir()
    env = {"HOME": str(fixture_home), "USERPROFILE": str(fixture_home), "PATH": os.environ["PATH"],
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
           "GIT_ALLOW_PROTOCOL": "file", "PYTHONNOUSERSITE": "1",
           **({"SystemRoot": os.environ["SystemRoot"]} if sys.platform == "win32" else {})}

    def run(arguments, *, cwd=ROOT, **kwargs):
        return subprocess.run(arguments, cwd=cwd, env=env, stdin=subprocess.DEVNULL, timeout=30, **kwargs)

    origin = root / "default.git"
    checkout = root / "normal-checkout"
    run(["git", "init", "--bare", "--quiet", "--initial-branch=main", origin], check=True)
    run(["git", "-C", origin, "fetch", "--quiet", "--no-tags", ROOT, f"{COMMIT}:refs/heads/main"], check=True)
    run(["git", "clone", "--no-local", "--quiet", "--config", "core.autocrlf=true", origin, checkout], check=True)
    installed = run(["git", "rev-parse", "HEAD"], cwd=checkout, capture_output=True, check=True).stdout
    assert installed.strip().decode("ascii") == COMMIT
    original_readme = git("show", f"{COMMIT}:README.md")
    assert b"\n" in original_readme and b"\r\n" not in original_readme
    assert (checkout / "README.md").read_bytes() == original_readme.replace(b"\n", b"\r\n"), (
        "The separate README control did not apply autocrlf."
    )
    sums = root / "SHA256SUMS"
    sums.write_bytes(f"{CANONICAL}  {built.name}\n".encode("ascii"))
    verify = [sys.executable, "-B", "tools/check_distribution.py", "--commit", COMMIT,
              "--release-tag", "v0.3.0-beta.6", "--archive", built, "--sha256sums", sums]
    run(verify, cwd=checkout, check=True)
    version = checkout / "plugins/claudexx/codexp_cli/VERSION"
    original = version.read_bytes()
    assert original.endswith(b"\n") and b"\r\n" not in original
    try:
        version.write_bytes(original.replace(b"\n", b"\r\n"))
        rejected = run(verify, cwd=checkout, capture_output=True)
        assert rejected.returncode == 1 and b"Distribution checkout differs from the committed file" in rejected.stderr
    finally:
        version.write_bytes(original)
    print("Default-branch CRLF checkout matched the pinned ZIP and a forced conversion was rejected.", flush=True)


def main(expected):
    observed = platform.machine().lower()
    assert observed == expected, f'Unexpected architecture: {observed}'
    with tempfile.TemporaryDirectory(prefix='cx-package-toolchains-') as name:
        root = Path(name).resolve(strict=True)
        built = measure(root)
        verify_checkout(root, built)


if __name__ == '__main__':
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument('--architecture', required=True)
    main(options.parse_args().architecture)
