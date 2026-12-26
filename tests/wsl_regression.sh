#!/bin/sh
# Only run in the temporary, SHA-pinned Ubuntu Base guest imported by Tests.
test "$PWD" = /root
test "$(id -u)" = 0
grep -qi microsoft-standard-wsl2 /proc/sys/kernel/osrelease
test -f source.tar
umask 022
# Install only the fixture prerequisites before entering the isolated namespace.
if ! (apt-get -qq update &&
      DEBIAN_FRONTEND=noninteractive apt-get -qq install --no-install-recommends \
          git iproute2 passwd python3 util-linux) >/tmp/claudexx-fixture-apt.log 2>&1; then
    echo "The disposable Ubuntu distribution could not install the fixture prerequisites." >&2
    exit 1
fi
groupadd --gid 1000 fixture
useradd --uid 1000 --gid 1000 --no-create-home --shell /bin/sh fixture

stage=$(mktemp -d /var/tmp/claudexx-wsl.XXXXXXXX)
test "$(findmnt -rn -o FSTYPE --target "$stage")" = ext4
install -d "$stage/repo" "$stage/home" "$stage/tmp"
tar --no-same-owner -xf source.tar -C "$stage/repo"
chown -R 1000:1000 "$stage"

unshare --mount --propagation private --net --pid --fork --mount-proc \
    /bin/sh -eu -s -- "$stage" <<'ISOLATED'
stage=$1
ip link set lo up

# WSL's host drives are attached with DrvFs or 9p. Detach those mounts only
# from this private namespace. The distribution and its Windows host retain them.
mounts=$(findmnt --raw --noheadings --output TARGET,FSTYPE)
printf '%s\n' "$mounts" | while read -r target type; do
    case "$type" in
        9p|drvfs|virtiofs)
            case "$target" in
                /mnt/[a-z]|/mnt/[a-z]/*|/mnt/wslg*|/usr/lib/wsl/*)
                    if findmnt --mountpoint "$target" >/dev/null; then
                        umount --recursive "$target"
                    fi ;;
                *) echo "Unexpected Windows-backed mount in the fixture namespace." >&2; exit 1 ;;
            esac ;;
    esac
done
types=$(findmnt --raw --noheadings --output FSTYPE)
test -n "$types"
if printf '%s\n' "$types" | grep -Eq '^(9p|drvfs|virtiofs)$'; then
    echo "A Windows-backed mount is still present in the fixture namespace." >&2
    exit 1
fi

cd "$stage/repo"
exec setpriv --reuid=1000 --regid=1000 --clear-groups --no-new-privs \
    env -i PATH="/usr/bin:/bin" HOME="$stage/home" TMPDIR="$stage/tmp" \
    XDG_CONFIG_HOME="$stage/home/.config" XDG_STATE_HOME="$stage/home/.local/state" \
    GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 GIT_ALLOW_PROTOCOL=file \
    PYTHONPATH=plugins/claudexx:. python3 -B - <<'PYTHON'
import os
import socket
import sys
from pathlib import Path
assert os.geteuid() == os.getegid() == 1000 and not os.getgroups()
assert [name for _, name in socket.if_nameindex()] == ["lo"]
with socket.socket() as probe:
    probe.settimeout(1)
    if probe.connect_ex(("192.0.2.1", 443)) == 0:
        raise RuntimeError("The fixture can reach a non-loopback address.")
with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
mount_types = {line.split(" - ", 1)[1].split()[0] for line in Path("/proc/self/mountinfo").read_text().splitlines()}
assert not mount_types.intersection({"9p", "drvfs", "virtiofs"})
print("WSL2 fixture verified an unprivileged user, loopback isolation and no Windows drive mounts.", flush=True)
os.execv(sys.executable, [sys.executable, "-B", "tests/run_regression.py"])
PYTHON
ISOLATED
