#!/usr/bin/env python3
"""Build a Claudexx plugin ZIP from the reviewed distribution inventory."""

import argparse
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "plugins" / "claudexx"
sys.path.insert(0, str(PACKAGE))

from codexp_cli.package_files import PLUGIN, read_member


def member_mode(relative):
    return 0o100755 if relative == Path("bin/codexp") else 0o100644


def build(destination):
    members = [(relative, read_member(PACKAGE, relative)) for relative in PLUGIN]
    if read_member(ROOT, Path("LICENSE")) != read_member(PACKAGE, Path("LICENSE")):
        raise ValueError("The package license differs from the root license.")
    with zipfile.ZipFile(destination, "x", zipfile.ZIP_DEFLATED) as output:
        for relative, content in members:
            info = zipfile.ZipInfo(relative.as_posix())
            info.create_system = 3
            info.external_attr = member_mode(relative) << 16
            output.writestr(info, content, compress_type=zipfile.ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    build(parser.parse_args().destination)
