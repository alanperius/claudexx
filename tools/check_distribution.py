#!/usr/bin/env python3
"""Check marketplace metadata and reproducibility on the current toolchain."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

from build_plugin import build, member_mode, PACKAGE, ROOT
from codexp_cli.package_files import PLUGIN, read_member


CATALOGS = (
    (".claude-plugin/marketplace.json", ".claude-plugin/plugin.json"),
    (".agents/plugins/marketplace.json", ".codex-plugin/plugin.json"),
)


def document(directory, relative):
    return json.loads((directory / relative).read_bytes())


def check_marketplaces():
    version = (PACKAGE / "codexp_cli/VERSION").read_text(encoding="utf-8").strip()
    for catalog, manifest in CATALOGS:
        plugins = document(ROOT, catalog)["plugins"]
        plugin_data = document(PACKAGE, manifest)
        sources = [entry["source"] for entry in plugins if entry["name"] == plugin_data["name"]]
        source, = sources
        source_path = source["path"] if isinstance(source, dict) else source
        if (ROOT / source_path).resolve() != PACKAGE or plugin_data["version"] != version:
            raise ValueError(f"Incorrect package source or version in {catalog} / {manifest}")
    return version


def check_committed_members():
    """Verify shipped Git modes and reject changes to checkout bytes."""
    plugin = PACKAGE.relative_to(ROOT)
    files = [Path("LICENSE"), *(Path(catalog) for catalog, _ in CATALOGS),
             *(plugin / member for member in PLUGIN)]
    entries = subprocess.check_output(["git", "ls-tree", "-r", "-z", "HEAD", "--", *(p.as_posix() for p in files)],
                                      cwd=ROOT, stdin=subprocess.DEVNULL, timeout=10)
    committed = {}
    for entry in entries.split(b"\0")[:-1]:
        attributes, name = entry.split(b"\t", 1)
        mode, kind, _ = attributes.split()
        committed[name] = (int(mode, 8), kind)
    for relative in files:
        name = relative.as_posix()
        package_member = relative.relative_to(plugin) if relative.is_relative_to(plugin) else relative
        if committed.get(name.encode("utf-8")) != (member_mode(package_member), b"blob"):
            raise ValueError(f"Unexpected committed mode for {name}")
        blob = subprocess.check_output(["git", "cat-file", "blob", f"HEAD:{relative.as_posix()}"],
                                       cwd=ROOT, stdin=subprocess.DEVNULL, timeout=10)
        if read_member(ROOT, relative) != blob:
            raise ValueError(f"Distribution checkout differs from the committed file: {relative.as_posix()}")


def check_zip():
    with tempfile.TemporaryDirectory(prefix="claudexx-package-") as directory:
        first = Path(directory) / "first.zip"
        second = Path(directory) / "second.zip"
        build(first)
        build(second)
        rebuilt = first.read_bytes()
        if rebuilt != second.read_bytes():
            raise ValueError("Two builds with this toolchain produced different ZIP bytes")
        with zipfile.ZipFile(first) as archive:
            if archive.namelist() != [member.as_posix() for member in PLUGIN] or archive.testzip():
                raise ValueError("Incorrect package inventory or CRC")
            for member in PLUGIN:
                name = member.as_posix()
                if (archive.getinfo(name).external_attr >> 16 != member_mode(member)
                        or archive.read(name) != read_member(PACKAGE, member)):
                    raise ValueError(f"Incorrect mode or contents for {name}")
        return rebuilt


def check_release_archive(archive, sums, rebuilt):
    if not archive.is_file() or not sums.is_file():
        raise ValueError("Provide the release ZIP and its SHA256SUMS file.")
    with sums.open("rb") as stream:
        checksum = stream.read(4097)
    match = re.fullmatch(rb"([0-9a-fA-F]{64}) [ *]([^\r\n]+)\r?\n?", checksum)
    if len(checksum) > 4096 or not match or match[2] != archive.name.encode("utf-8"):
        raise ValueError("SHA256SUMS must contain one entry naming the supplied ZIP.")
    with archive.open("rb") as stream:
        downloaded = stream.read(len(rebuilt) + 1)
    if len(downloaded) != len(rebuilt):
        raise ValueError("Release ZIP has a different size from the rebuilt package.")
    digest = hashlib.sha256(downloaded).hexdigest()
    if digest.encode("ascii") != match[1].lower():
        raise ValueError("Release ZIP does not match SHA256SUMS.")
    if downloaded != rebuilt:
        raise ValueError("Release ZIP bytes differ from the rebuilt package.")
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--committed", action="store_true", help="compare every distributed file with its HEAD blob")
    parser.add_argument("--commit", help="full reviewed commit ID for release verification")
    parser.add_argument("--release-tag", help="expected release version with its v prefix")
    parser.add_argument("--require-tag", action="store_true",
                        help="require the fetched Git tag to resolve to the reviewed commit")
    parser.add_argument("--archive", type=Path, help="release ZIP to verify")
    parser.add_argument("--sha256sums", type=Path, help="published checksum file")
    args = parser.parse_args()
    release_inputs = (args.commit, args.release_tag, args.archive, args.sha256sums)
    checking_release = all(item is not None for item in release_inputs)
    if any(item is not None for item in release_inputs) and not checking_release:
        parser.error("Release verification requires --commit, --release-tag, --archive and --sha256sums.")
    if args.require_tag and not checking_release:
        parser.error("--require-tag requires release verification inputs.")
    if checking_release:
        head = subprocess.check_output(["git", "rev-parse", "--verify", "HEAD^{commit}"],
                                       cwd=ROOT, stdin=subprocess.DEVNULL, timeout=10).decode("ascii").strip()
        if args.commit != head:
            parser.error("Check out the exact reviewed commit before verifying the release ZIP.")
    if args.committed or checking_release:
        check_committed_members()
    version = check_marketplaces()
    if checking_release and args.release_tag != f"v{version}":
        parser.error("The release tag does not match the committed package version.")
    if args.require_tag:
        tagged = subprocess.run(["git", "rev-parse", "--verify", f"refs/tags/{args.release_tag}^{{commit}}"],
                                cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        if tagged.returncode or tagged.stdout.strip() != head.encode("ascii"):
            parser.error("The fetched release tag must resolve to the exact reviewed commit.")
    rebuilt = check_zip()
    if checking_release:
        try:
            digest = check_release_archive(args.archive, args.sha256sums, rebuilt)
        except (OSError, ValueError) as error:
            parser.exit(1, f"{error}\n")
        print(f"Verified ZIP for {args.release_tag} at {args.commit} (SHA-256 {digest}).")
    else:
        print(f"Claudexx {version}: two identical ZIPs, {len(PLUGIN)} package members, both catalogs checked")


if __name__ == "__main__":
    main()
