#!/usr/bin/env python3
"""Compare the two fixture caches to the checked-out marketplace package."""

import os
from pathlib import Path

from check_distribution import check_marketplaces, PACKAGE
from codexp_cli.package_files import PLUGIN, read_member


def check_cache(environment, catalog, version):
    home = Path(os.environ[environment]).resolve(strict=True)
    package = home / "plugins/cache" / catalog / "claudexx" / version
    if package.resolve(strict=True) != package:
        raise ValueError(f"{catalog}: package is not physical")
    inventory = {member.relative_to(package) for member in package.rglob("*")
                 if member.is_symlink() or member.is_file()}
    if inventory != set(PLUGIN):
        raise ValueError(f"{catalog}: package inventory differs")
    for member in PLUGIN:
        if read_member(package, member) != read_member(PACKAGE, member):
            raise ValueError(f"{catalog}: package content differs at {member}")
    if not (package / "bin/codexp").stat().st_mode & 0o111:
        raise ValueError(f"{catalog}: the installed launcher is not executable")
    print(f"{catalog}: {version}, {len(inventory)} matching package files")


if __name__ == "__main__":
    version = check_marketplaces()
    check_cache("CLAUDE_CONFIG_DIR", "claudexx-marketplace", version)
    check_cache("CODEX_HOME", "claudexx-local", version)
