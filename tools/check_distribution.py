#!/usr/bin/env python3
"""Check marketplace metadata and reproducibility on the current toolchain."""

import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import zipfile

from build_plugin import build, PACKAGE, ROOT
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
    """Reject line-ending conversion or other differences in the release checkout."""
    plugin = PACKAGE.relative_to(ROOT)
    files = [Path("LICENSE"), *(Path(catalog) for catalog, _ in CATALOGS),
             *(plugin / member for member in PLUGIN)]
    for relative in files:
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
        if first.read_bytes() != second.read_bytes():
            raise ValueError("Two builds with this toolchain produced different ZIP bytes")
        with zipfile.ZipFile(first) as archive:
            if archive.namelist() != [member.as_posix() for member in PLUGIN] or archive.testzip():
                raise ValueError("Incorrect package inventory or CRC")
            for member in PLUGIN:
                name = member.as_posix()
                expected_mode = 0o100755 if name == "bin/codexp" else 0o100644
                if (archive.getinfo(name).external_attr >> 16 != expected_mode
                        or archive.read(name) != read_member(PACKAGE, member)):
                    raise ValueError(f"Incorrect mode or contents for {name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--committed", action="store_true", help="compare every distributed file with its HEAD blob")
    if parser.parse_args().committed:
        check_committed_members()
    version = check_marketplaces()
    check_zip()
    print(f"Claudexx {version}: two identical ZIPs, {len(PLUGIN)} package members, both catalogs checked")
