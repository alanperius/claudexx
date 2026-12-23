"""Verify Linux mount identity and permissions on a dedicated WSL2 fixture."""

import errno
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys
from unittest.mock import patch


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


def descriptor_mount(fdinfo, mountinfo):
    ids = [line.partition(":")[2].strip() for line in fdinfo.splitlines() if line.startswith("mnt_id:")]
    if len(ids) != 1 or not ids[0].isascii() or not ids[0].isdigit():
        raise ValueError("The open file did not have one valid mount ID.")
    matches = [line.partition(" - ") for line in mountinfo.splitlines() if line.split(" ", 1)[0] == ids[0]]
    if len(matches) != 1:
        raise ValueError("The open file did not have one mount record.")
    _, separator, details = matches[0]
    fields = details.split()
    if not separator or len(fields) != 3:
        raise ValueError("The open file's mount record has an unexpected format.")
    return tuple(fields)


def existing_directory_mount(path):
    # O_PATH inspects a directory without obtaining write access or reading it.
    # A missing state directory uses the mount of the ancestor we actually opened.
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("The fixture requires an absolute path without parent traversal.")
    flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    descriptor = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:]:
            try:
                child = os.open(part, flags, dir_fd=descriptor)
            except FileNotFoundError:
                break
            os.close(descriptor)
            descriptor = child
        proc = Path("/proc/self")
        info = (proc / "fdinfo" / str(descriptor)).read_text()
        mounts = (proc / "mountinfo").read_text(errors="surrogateescape")
        return descriptor_mount(info, mounts)
    finally:
        os.close(descriptor)


def verify_descriptor_boundary(fixture, state):
    guest = Path.home()
    guest_mount = existing_directory_mount(guest)
    target_mount = existing_directory_mount(state)
    if guest_mount[0] != "ext4" or target_mount[0] not in {"9p", "drvfs"}:
        raise ValueError("Did not observe ext4 guest storage and a Windows-backed state candidate.")
    missing = "synthetic-not-created"
    for directory, expected in ((guest, guest_mount), (fixture, target_mount)):
        if (directory / missing).exists() or existing_directory_mount(directory / missing / "child") != expected:
            raise ValueError("Could not qualify the existing ancestor of a missing directory.")
    alias = guest / "synthetic-mount-alias"
    alias.symlink_to(fixture, target_is_directory=True)
    try:
        try:
            existing_directory_mount(alias / "synthetic-state")
        except OSError as exc:
            if exc.errno not in {errno.ENOTDIR, errno.ELOOP}:
                raise
        else:
            raise ValueError("The no-follow mount probe accepted a symlink.")
    finally:
        alias.unlink()
    filesystem, source, options = target_mount
    mount_tag = bool(re.search(r"(?:^|[,;])aname=drvfs(?:$|[,;])", options))
    drive_source = bool(re.match(r"^[A-Za-z]:[\\/]", source))
    print("Descriptor mount IDs distinguished WSL2 ext4 and DrvFS, including missing targets; symlinks were refused.")
    # Report only fixed categories, never the source, root, path or mount options.
    print(f"Windows-backed fixture class: {filesystem}, DrvFS tag: {mount_tag}, drive source: {drive_source}.")


def main():
    mountpoint, expected_root = sys.argv[1:]
    fixture = Path(mountpoint)
    require_fixture_mount(fixture, expected_root)

    from codexp_cli import bridge, codex_plugin, codexp, history, platform_paths

    state = fixture / "synthetic-state"
    fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fchmod(fd, 0o700)
        if stat.S_IMODE(os.fstat(fd).st_mode) != 0o700:
            raise RuntimeError("DrvFS did not report the expected Linux metadata mode.")
    finally:
        os.close(fd)
    verify_descriptor_boundary(fixture, state)
    def require_rejection(check):
        try:
            check()
        except (ValueError, history.TransferError) as exc:
            if "on the WSL guest filesystem" not in str(exc):
                raise
        else:
            raise RuntimeError("The prototype accepted a Windows-backed private path.")

    absent = fixture / "synthetic-not-created"
    require_rejection(lambda: history.private_dir(state))
    require_rejection(lambda: history.private_dir(absent))
    require_rejection(lambda: history.require_profile(state))
    require_rejection(lambda: codexp.codex_home(state))
    require_rejection(lambda: history.atomic_json(state / "test.json", {"synthetic": True}))
    with patch.dict(os.environ, {"CODEXP_HOME": str(absent)}):
        require_rejection(platform_paths.private_state)
    def try_lock():
        with history.locked(state):
            pass

    require_rejection(try_lock)
    if (state / "lock").exists():
        raise RuntimeError("Rejecting the Windows-backed lock wrote to the fixture.")
    receipt = "00000000-0000-4000-8000-000000000002"
    delta = bridge.delta_path(state, receipt)
    synthetic = b'{"fixture":"private segment"}'
    descriptor = os.open(delta, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as writer:
            writer.write(synthetic)
        require_rejection(lambda: bridge.read_delta(state, receipt))
        if delta.read_bytes() != synthetic:
            raise RuntimeError("Refusing a mounted receipt changed the fixture data.")
    finally:
        delta.unlink()
    guidance = "Keep private Claudexx and agent data on the WSL guest filesystem."
    launcher = Path.cwd() / "plugins/claudexx/bin/codexp"
    result = subprocess.run([launcher, "storage"], env={**os.environ, "CODEXP_HOME": str(absent)},
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=10, text=True, close_fds=True)
    if result.returncode != 1 or guidance not in result.stderr or str(fixture) in result.stderr:
        raise RuntimeError("The CLI did not expose the expected private-storage guidance.")
    with patch.dict(os.environ, {"CODEX_HOME": str(state)}):
        hook = codex_plugin.hook_result({"session_id": "00000000-0000-4000-8000-000000000001", "turn_id": "synthetic-turn"},
                                        copy=False)
    if hook.get("continue") is not False or guidance not in hook.get("systemMessage", ""):
        raise RuntimeError("The Codex hook did not stop with the expected private-storage guidance.")
    print("The CLI and Codex hook reported the guest-storage guidance without exposing the fixture path.")
    if absent.exists() or (state / "test.json").exists():
        raise RuntimeError("The rejected operations modified the Windows-backed fixture.")
    print("The prototype refused eight Windows-backed private operations, including the lock and receipt boundaries.")


if __name__ == "__main__":
    main()
