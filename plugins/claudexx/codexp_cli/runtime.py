"""Keep the lookup helper usable after the marketplace rotates its cache."""

import errno
import hashlib
from pathlib import Path
import shutil
import tempfile
import uuid

from . import history as h, package_files


def lookup_launcher(plugin_launcher, state_root):
    package = Path(plugin_launcher).parent.parent
    contents = []
    digest = hashlib.sha256()
    for relative in package_files.LOOKUP:
        try:
            data = package_files.read_member(package, relative)
        except (OSError, ValueError) as exc:
            raise h.TransferError("The Claudexx lookup package has an unexpected file.") from exc
        contents.append((relative, data))
        digest.update(str(relative).encode() + b"\x00" + hashlib.sha256(data).digest())
    root = h.private_dir(state_root / "lookup")
    release = root / digest.hexdigest()[:24]
    if not release.exists() and not release.is_symlink():
        temporary = (h.private_dir(root / f".package-{uuid.uuid4().hex}") if h.win
                     else Path(tempfile.mkdtemp(prefix=".package-", dir=root)))
        try:
            for relative, data in contents:
                path = temporary / relative
                if h.win:
                    h.private_dir(path.parent)
                    h.win.atomic_write(path, data)
                else:
                    path.parent.mkdir(mode=0o700, exist_ok=True)
                    path.write_bytes(data)
                    path.chmod(0o700 if relative == package_files.LOOKUP[0] else 0o600)
            try:
                temporary.rename(release)
            except OSError as exc:
                if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                    raise
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)
    h.private(release, directory=True)
    for relative, data in contents:
        path = release / relative
        h.private(path.parent, directory=True)
        if h.private(path).read_bytes() != data:
            raise h.TransferError("The private Claudexx lookup package failed verification.")
    return release / ("bin/codexp.py" if h.win else "bin/codexp")
