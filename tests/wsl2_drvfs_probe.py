"""WSL2 DrvFS permissions probe for a single dedicated synthetic mount."""

import os
from pathlib import Path
import re
import socket
import stat
import sys


WINDOWS_MOUNT_TYPES = {"9p", "drvfs", "virtiofs"}
FIXTURE_MARKER = b"claudexx-wsl-disposable\n"


def require_isolation(mountinfo, mountpoint, expected_root):
    windows_mounts = []
    for line in mountinfo.splitlines():
        path_fields, filesystem_fields = line.split(" - ", 1)
        filesystem = filesystem_fields.split()[0]
        if filesystem in WINDOWS_MOUNT_TYPES:
            _, _, _, root, target, *_ = path_fields.split()
            root = re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), root)
            windows_mounts.append((root, target, filesystem))
    if len(windows_mounts) != 1:
        raise ValueError("Expected exactly one Windows-backed mount.")
    root, target, filesystem = windows_mounts[0]
    if root != expected_root or target != mountpoint or filesystem not in {"9p", "drvfs"}:
        raise ValueError("The Windows-backed mount is not the selected fixture subtree.")


def require_fixture_mount(mountpoint, expected_root):
    if os.getuid() != 1000 or os.geteuid() != 1000 or os.getgid() != 1000 or os.getgroups():
        raise RuntimeError("The probe requires the dedicated unprivileged fixture user.")
    if [name for _, name in socket.if_nameindex()] != ["lo"]:
        raise RuntimeError("The probe requires a loopback-only network namespace.")
    require_isolation(Path("/proc/self/mountinfo").read_text(), str(mountpoint), expected_root)
    marker = mountpoint / "fixture-marker"
    with os.fdopen(os.open(marker, os.O_RDONLY | os.O_NOFOLLOW), "rb") as handle:
        if handle.read(len(FIXTURE_MARKER) + 1) != FIXTURE_MARKER:
            raise RuntimeError("The synthetic Windows fixture marker does not match.")


def main():
    mountpoint, expected_root = sys.argv[1:]
    fixture = Path(mountpoint)
    require_fixture_mount(fixture, expected_root)

    from codexp_cli.history import private_dir

    state = fixture / "synthetic-state"
    fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fchmod(fd, 0o700)
        if stat.S_IMODE(os.fstat(fd).st_mode) != 0o700:
            raise RuntimeError("DrvFS did not report the expected Linux metadata mode.")
    finally:
        os.close(fd)
    if private_dir(state) != state:
        raise RuntimeError("The product did not accept the synthetic directory.")
    print("The unchanged POSIX private-directory check accepted the DrvFS fixture's Linux mode.")


if __name__ == "__main__":
    main()
