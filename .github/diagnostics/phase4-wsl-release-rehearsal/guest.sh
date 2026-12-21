#!/bin/sh
set -eu
umask 077

payload=$1
case "$payload" in
    /mnt/[a-z]/*/ClaudexxFixture*/payload) ;;
    *) exit 2 ;;
esac
test "$(id -u)" -eq 0
test "$(uname -m)" = x86_64
grep -qi microsoft-standard-wsl2 /proc/sys/kernel/osrelease
. /etc/os-release
test "$ID" = ubuntu
test "$VERSION_ID" = 24.04
test -r "$payload/SHA256SUMS"

for root in /fixture /assets /native-codex /native-claude /diag; do
    test ! -e "$root" && test ! -L "$root" || exit 2
done
# Provision only these signed Ubuntu dependencies before the network namespace.
apt_log=$(mktemp /tmp/claudexx-rehearsal-apt.XXXXXXXX)
if ! (apt-get -qq update &&
      DEBIAN_FRONTEND=noninteractive apt-get -qq install --no-install-recommends \
          git iproute2 passwd python3 util-linux) >"$apt_log" 2>&1; then
    echo 'The disposable WSL distribution could not install fixture prerequisites.' >&2
    exit 1
fi
groupadd --gid 1000 fixture
useradd --uid 1000 --gid 1000 --no-create-home --home-dir /fixture/account-home --shell /bin/sh fixture

install -d -m 0755 /fixture
test "$(findmnt -rn -o FSTYPE --target /fixture)" = ext4
install -d -m 0755 /assets /native-codex /native-claude /diag
stage=$(mktemp -d /var/tmp/claudexx-rehearsal.XXXXXXXX)
test "$(findmnt -rn -o FSTYPE --target "$stage")" = ext4
for file in SHA256SUMS source.bundle beta4.zip codex.tar.gz claude.bin guest.sh lifecycle.py prepare_catalog.py report.py; do
    test -f "$payload/$file" && test ! -L "$payload/$file" || exit 2
    install -m 0600 "$payload/$file" "$stage/$file"
done
(cd "$stage" && sha256sum --check --strict --status SHA256SUMS)
install -m 0644 "$stage/beta4.zip" /assets/beta4.zip
install -m 0644 "$stage/lifecycle.py" "$stage/prepare_catalog.py" "$stage/report.py" /diag/
install -m 0755 "$stage/claude.bin" /native-claude/claude
tar --extract --gzip --same-permissions --no-same-owner --file "$stage/codex.tar.gz" --directory /native-codex

catalog=/fixture/catalog-input.git
beta4=370ded00c69735802074090a846a1a800219c2e9
beta6=a28b0dc6df8b4802779e149eaf5a86dd8348bad5
phase4=b87664c918bc57269e9e090b02a288d4c1e0afab
phase4_diagnostic=576ec3706d91aecc97796ab09106dd43cf45f30d
git_catalog() {
    GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0 GIT_ALLOW_PROTOCOL=file \
        git --git-dir="$catalog" -c core.hooksPath=/dev/null "$@"
}
git_catalog init --bare --quiet --template=
git_catalog fetch --quiet --no-tags "$stage/source.bundle" \
    refs/tags/v0.3.0-beta.4:refs/tags/v0.3.0-beta.4 \
    refs/remotes/origin/release/beta6-candidate:refs/heads/beta6 \
    refs/remotes/origin/ci/phase4-linux-recovery:refs/heads/phase4-diagnostic
test "$(git_catalog rev-parse 'refs/tags/v0.3.0-beta.4^{commit}')" = "$beta4"
test "$(git_catalog rev-parse 'refs/tags/v0.3.0-beta.4^{tree}')" = cd284a237fdacee9b870c9030bbf0a8f45eec689
test "$(git_catalog rev-parse refs/heads/beta6)" = "$beta6"
test "$(git_catalog rev-parse 'refs/heads/beta6^{tree}')" = b6b417a9998f022203793be74be88b46793cc344
test "$(git_catalog rev-parse refs/heads/phase4-diagnostic)" = "$phase4_diagnostic"
test "$(git_catalog rev-parse 'refs/heads/phase4-diagnostic^')" = "$phase4"
test "$(git_catalog rev-parse "$phase4^{tree}")" = ade0e5839695b92ab02737cb1c7c2d1bcf30baa9
test "$(git_catalog rev-parse "$phase4~3")" = "$beta6"
git_catalog update-ref refs/heads/beta4 "$beta4"
git_catalog update-ref refs/heads/phase4 "$phase4"
git_catalog update-ref -d refs/heads/phase4-diagnostic "$phase4_diagnostic"
git_catalog update-ref -d refs/tags/v0.3.0-beta.4
git_catalog symbolic-ref HEAD refs/heads/beta6
test -z "$(git_catalog tag --list)"
test -z "$(git_catalog remote)"

install -d -m 0700 /fixture/account-home /fixture/home /fixture/market /fixture/tmp
chown -R 1000:1000 /fixture
unshare --mount --propagation private --net --pid --fork --mount-proc /bin/sh -eu -s <<'ISOLATED'
ip link set lo up
mounts=$(findmnt --raw --noheadings --output TARGET,FSTYPE)
printf '%s\n' "$mounts" | while read -r target type; do
    case "$type" in
        9p|drvfs|virtiofs)
            case "$target" in
                /mnt/[a-z]|/mnt/[a-z]/*|/mnt/wslg*|/usr/lib/wsl/*)
                    if findmnt --mountpoint "$target" >/dev/null; then
                        umount --recursive "$target"
                    fi ;;
                *) echo 'Unexpected Windows-backed mount in the fixture namespace.' >&2; exit 1 ;;
            esac ;;
    esac
done
if findmnt --raw --noheadings --output FSTYPE | grep -Eq '^(9p|drvfs|virtiofs)$'; then
    echo 'A Windows-backed mount is still present in the fixture namespace.' >&2
    exit 1
fi

cd /fixture
exec setpriv --reuid=1000 --regid=1000 --clear-groups --no-new-privs \
    env -i PATH=/usr/bin:/bin /bin/sh -eu -s <<'UNPRIVILEGED'
python3 -IB - <<'PREFLIGHT'
from pathlib import Path
import errno
import os
import platform
import socket
import subprocess

assert (os.getuid(), os.geteuid(), os.getgid(), os.getegid()) == (1000, 1000, 1000, 1000)
assert not os.getgroups()
assert platform.machine() == 'x86_64' and 'microsoft-standard-wsl2' in platform.release().lower()
assert 'VERSION_ID="24.04"' in Path('/etc/os-release').read_text().splitlines()
assert Path.home() == Path('/fixture/account-home')
assert set(os.environ) <= {'PATH', 'PWD', 'LC_CTYPE', 'SHLVL', '_'}
status = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines())
assert status['NoNewPrivs'].strip() == '1' and int(status['CapEff'], 16) == 0
mount_types = {line.split(' - ', 1)[1].split()[0] for line in Path('/proc/self/mountinfo').read_text().splitlines()}
assert not mount_types.intersection({'9p', 'drvfs', 'virtiofs'})
for directory in ('/fixture', '/fixture/market', '/fixture/home', '/fixture/tmp', '/assets', '/native-claude', '/native-codex', '/diag'):
    assert Path(directory).resolve(strict=True) == Path(directory)
    observed = subprocess.run(['/usr/bin/findmnt', '-rn', '-o', 'FSTYPE', '--target', directory],
                              check=True, capture_output=True, timeout=3, stdin=subprocess.DEVNULL)
    assert observed.stdout == b'ext4\n'
for directory in ('/assets', '/native-claude', '/native-codex', '/diag'):
    assert not os.access(directory, os.W_OK)
assert {name for _, name in socket.if_nameindex()} == {'lo'}
with socket.socket() as connection:
    connection.settimeout(1)
    try:
        connection.connect(('192.0.2.1', 9))
    except OSError as error:
        assert error.errno in {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.EPERM, errno.EACCES}
    else:
        raise AssertionError('Unexpected external connection')
with socket.socket() as server, socket.socket() as client:
    server.settimeout(1)
    client.settimeout(1)
    server.bind(('127.0.0.1', 0))
    server.listen(1)
    client.connect(server.getsockname())
    with server.accept()[0] as peer:
        assert peer.getpeername()[0] == '127.0.0.1'
for file in ('/native-codex/bin/codex', '/native-claude/claude'):
    with Path(file).open('rb') as stream:
        header = stream.read(20)
    assert header[:6] == b'\x7fELF\x02\x01' and int.from_bytes(header[18:20], 'little') == 0x3e
print('WSL2 Ubuntu 24.04 x64 with private ext4, unprivileged user, loopback and no Windows mounts confirmed.')
PREFLIGHT
export HOME=/fixture/home TMPDIR=/fixture/tmp GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_TERMINAL_PROMPT=0 GIT_ALLOW_PROTOCOL=file
python3 -IB /diag/prepare_catalog.py
status=0
python3 -IB /diag/lifecycle.py >/fixture/out.jsonl 2>/fixture/status.log || status=$?
python3 -IB /diag/report.py "$status"
UNPRIVILEGED
ISOLATED
