#!/bin/sh
set -eu
umask 077

payload=$1
fixture_ref=$2
mode=${3:-qualification}
case "$mode" in redraw|qualification) ;; *) exit 2 ;; esac
case "$payload" in
    /mnt/[a-z]/*/ClaudexxFixture*/payload) ;;
    *) exit 2 ;;
esac
case "$fixture_ref" in
    refs/heads/ClaudexxFixture*) ;;
    *) exit 2 ;;
esac
test "$(id -u)" -eq 0
test -r "$payload/SHA256SUMS"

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
install -d "$stage/repo" "$stage/previous" "$stage/codex" "$stage/claude" "$stage/wheels" "$stage/home" "$stage/tmp"
for artifact in SHA256SUMS product.bundle codex.tar.gz claude.bin pyte.whl wcwidth.whl fixture.sh observer.py wsl2_drvfs_probe.py managed.py managed_resume.py pair-diagnostics.patch hook-observer.py redraw.py receipt-fix.patch fresh-receipt.py; do
    install -m 0600 "$payload/$artifact" "$stage/$artifact"
done
(
    cd "$stage"
    sha256sum --check --strict --status SHA256SUMS
)
git init --bare --quiet "$stage/product.git"
git -C "$stage/product.git" -c protocol.file.allow=always fetch --quiet --no-tags "$stage/product.bundle" "$fixture_ref"
product=$(git -C "$stage/product.git" rev-parse --verify FETCH_HEAD)
product_tree=$(git -C "$stage/product.git" rev-parse --verify 'FETCH_HEAD^{tree}')
test "$product" = c017254944a291038dabe6a31940f90c6dbba9a2
test "$product_tree" = 371605b83a3d42de29cf408e55791598e196256c
git -C "$stage/product.git" -c tar.umask=0022 archive --format=tar --output="$stage/product.tar" "$product"
tar --extract --same-permissions --file "$stage/product.tar" --directory "$stage/repo"
git init --bare --quiet "$stage/tree-check.git"
git --git-dir "$stage/tree-check.git" --work-tree "$stage/repo" \
    -c core.bare=false -c core.fileMode=true -c core.autocrlf=false add --all --force
archive_tree=$(git --git-dir "$stage/tree-check.git" write-tree)
if [ "$archive_tree" != "$product_tree" ]; then
    echo "The extracted fixture does not match the pinned Git tree." >&2
    exit 1
fi
echo "The extracted fixture matches the pinned Git tree and file modes."

# The previous release is pinned to the commit behind the published beta.4 tag.
previous=370ded00c69735802074090a846a1a800219c2e9
git -C "$stage/product.git" merge-base --is-ancestor "$previous" "$product"
test "$(git -C "$stage/product.git" rev-parse --verify "${previous}^{tree}")" = cd284a237fdacee9b870c9030bbf0a8f45eec689
git -C "$stage/product.git" -c tar.umask=0022 archive --format=tar --output="$stage/previous.tar" "$previous" plugins/claudexx
tar --extract --same-permissions --file "$stage/previous.tar" --directory "$stage/previous"
test -x "$stage/previous/plugins/claudexx/bin/codexp"

# Pair from the exact product export. Qualification applies only the proposed
# fixture fix and verifies the resulting source before either native run.
mkdir "$stage/pair-diagnostic"
cp "$stage/repo/tests/native_agent_pair.py" "$stage/pair-diagnostic/native_agent_pair.py"
if [ "$mode" = qualification ]; then
    patch_file=$stage/receipt-fix.patch
    patch_strip=2
else
    patch_file=$stage/pair-diagnostics.patch
    patch_strip=1
    cp "$stage/redraw.py" "$stage/pair-diagnostic/wsl2_redraw_control.py"
fi
git -C "$stage/pair-diagnostic" apply --check -p"$patch_strip" "$patch_file"
git -C "$stage/pair-diagnostic" apply -p"$patch_strip" "$patch_file"
if [ "$mode" = qualification ]; then
    (cd "$stage/pair-diagnostic" && printf '%s  %s\n' be39037c0d741ce85204d89b8b508f4fd189cc3a0675c2ff13f9c22f477d0540 native_agent_pair.py | sha256sum --check --strict --status)
    echo 'The exact tests-only candidate is active for both WSL2 pairing surfaces.'
fi

tar --extract --gzip --file "$stage/codex.tar.gz" --directory "$stage/codex"
install -m 0755 "$stage/claude.bin" "$stage/claude/claude"
install -m 0644 "$stage/pyte.whl" "$stage/wcwidth.whl" "$stage/wheels/"
chown -R 1000:1000 "$stage"

unshare --mount --propagation private --net --pid --fork --mount-proc \
    /bin/sh -eu -s -- "$stage" "$mode" <<'ISOLATED'
stage=$1
mode=$2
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
if findmnt --raw --noheadings --output FSTYPE | grep -Eq '^(9p|drvfs|virtiofs)$'; then
    echo "A Windows-backed mount is still present in the fixture namespace." >&2
    exit 1
fi

cd "$stage/repo"
exec setpriv --reuid=1000 --regid=1000 --clear-groups --no-new-privs \
    env -i PATH="$stage/codex/bin:/usr/bin:/bin" HOME="$stage/home" TMPDIR="$stage/tmp" \
    XDG_CONFIG_HOME="$stage/home/.config" XDG_STATE_HOME="$stage/home/.local/state" \
    GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 GIT_ALLOW_PROTOCOL=file \
    PYTHONPATH="plugins/claudexx:tests:.:$stage/wheels/pyte.whl:$stage/wheels/wcwidth.whl" \
    python3 -B - "$stage/claude/claude" "$stage/previous/plugins/claudexx" "$stage" "$mode" <<'PYTHON'
from hashlib import sha256
from pathlib import Path
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile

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
def run(arguments, **output):
    return subprocess.run([sys.executable, "-B", *arguments], stdin=subprocess.DEVNULL, close_fds=True, **output)

stage = Path(sys.argv[3])
mode = sys.argv[4]
archive = stage / "integrated.zip"
run(["tools/build_plugin.py", str(archive)], check=True)
assert sha256(archive.read_bytes()).hexdigest() == "18fe885ddfec28c526f084ab3a4bbbac7cdfd0f1c88b6e983dd0410bb0a95a59"
print("The WSL2 guest rebuilt the exact integrated ZIP.", flush=True)

diagnostics = stage / "pair-diagnostic"
pair_env = {**os.environ, "CLAUDEXX_WSL_PAIR_DIAGNOSTICS": str(diagnostics),
            "PYTHONPATH": str(diagnostics) + os.pathsep + os.environ["PYTHONPATH"]}
if mode == "redraw":
    pair_env["CLAUDEXX_WSL_HOOK_OBSERVER"] = str(stage / "hook-observer.py")
    pair_env["CLAUDEXX_WSL_REDRAW_CONTROL"] = "1"
    run([str(stage / "managed_resume.py"), sys.argv[1], str(stage / "codex/bin/codex"), "1"],
        check=True, env=pair_env)
    raise SystemExit(0)

root = Path(tempfile.mkdtemp(prefix="cx-mgr.", dir=stage))
for name in ("home", "codex", "workspace", "tmp"):
    (root / name).mkdir(mode=0o700)
managed_env = {**os.environ, "HOME": str(root / "home"), "CODEX_HOME": str(root / "codex"),
               "TMPDIR": str(root / "tmp"), "XDG_CONFIG_HOME": str(root / "home/.config"),
               "XDG_STATE_HOME": str(root / "home/.local/state")}
run([str(stage / "managed.py"), str(root)], check=True, env=managed_env)
# If the daemon did not confirm shutdown, leave the fixture for WSL teardown.
shutil.rmtree(root)

run(["tests/run_regression.py"], check=True)
run([str(stage / "fresh-receipt.py")], check=True, env=pair_env)
pair_env["CLAUDEXX_WSL_VERIFY_COMPOSER"] = "1"
with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
    result = run(["tests/native_codex_plugin.py", "--beta4", sys.argv[2]], stdout=stdout, stderr=stderr)
    if result.returncode != 0:
        raise RuntimeError(f"The isolated WSL2 rollback fixture failed (exit {result.returncode}).")
    stdout.seek(0)
    summary = json.loads(stdout.read(4096))
    assert stdout.read(1) == b""
    assert summary["older_plugin_roundtrip_and_reinstall"] is True
    assert summary["native_codex"] is True and summary["same_thread_increment"] is True
    assert summary["return_through_claude_hooks"] == "simulated"
print("WSL2 beta.4 rollback and reinstall passed with native Codex and simulated Claude hooks.", flush=True)
result = run([str(stage / "managed_resume.py"), sys.argv[1], str(stage / "codex/bin/codex"), "10"], env=pair_env)
if result.returncode:
    print(f"The managed-resume fixture failed (exit {result.returncode}).", file=sys.stderr, flush=True)
    raise SystemExit(1)
PYTHON
ISOLATED

if [ "$mode" = redraw ]; then exit 0; fi

# Keep the normal paired test on ext4. For the mounted-workspace test, expose
# only the disposable Windows subtree inside a separate namespace.
probe_root=${payload%/payload}/mounted-probe
if ! unshare --mount --propagation private --net --pid --fork --mount-proc \
    /bin/sh -eu -s -- "$stage" "$probe_root" 2>"$stage/drvfs-probe.log" <<'DRVFS'
stage=$1
probe_root=$2
relative=${probe_root#/mnt/}
drive=${relative%%/*}
case "$drive" in
    [a-z]) ;;
    *) exit 2 ;;
esac
windows_root=/${relative#*/}
volume=$stage/windows-volume
visible=$stage/windows-fixture
mkdir "$volume" "$visible"

# Detach drive mounts inherited from the distribution before mounting the
# same drive with metadata. Changes affect only this private namespace.
findmnt --raw --noheadings --output TARGET,FSTYPE | while read -r target type; do
    case "$type" in
        9p|drvfs|virtiofs)
            if findmnt --mountpoint "$target" >/dev/null; then
                umount --recursive "$target"
            fi ;;
    esac
done
if findmnt --raw --noheadings --output FSTYPE | grep -Eq '^(9p|drvfs|virtiofs)$'; then
    echo 'Could not isolate the DrvFS mode probe namespace.' >&2
    exit 1
fi
mount -t drvfs "$(printf '%s' "$drive" | tr '[:lower:]' '[:upper:]'):" "$volume" -o metadata,uid=1000,gid=1000
mount --bind "$volume$windows_root" "$visible"
umount "$volume"
ip link set lo up
cd "$stage/repo"
setpriv --reuid=1000 --regid=1000 --clear-groups --no-new-privs \
    env -i PATH=/usr/bin:/bin HOME="$stage/home" PYTHONPATH="plugins/claudexx" \
    python3 -B "$stage/wsl2_drvfs_probe.py" "$visible" "$windows_root"
exec setpriv --reuid=1000 --regid=1000 --clear-groups --no-new-privs \
    env -i PATH="$stage/codex/bin:/usr/bin:/bin" HOME="$stage/home" TMPDIR="$stage/tmp" \
    XDG_CONFIG_HOME="$stage/home/.config" XDG_STATE_HOME="$stage/home/.local/state" \
    GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 GIT_ALLOW_PROTOCOL=file \
    PYTHONPATH="$stage/pair-diagnostic:$stage/repo/tests:plugins/claudexx:$stage/wheels/pyte.whl:$stage/wheels/wcwidth.whl" \
    /bin/sh -eu -s -- "$stage" "$visible" "$windows_root" <<'WORKTREE'
stage=$1
visible=$2
windows_root=$3
repository=$visible/canonical-repository
workspace="$visible/workspace with spaces"
git init --quiet --initial-branch=main "$repository"
printf 'Only synthetic Git worktree data.\n' > "$repository/synthetic.txt"
git -C "$repository" add -- synthetic.txt
git -C "$repository" -c user.name='Claudexx Fixture' -c user.email='fixture@example.invalid' \
    commit --quiet -m 'Add the synthetic workspace fixture'
git -C "$repository" worktree add --quiet -b fixture-linked "$workspace"
test "$(git -C "$workspace" rev-parse --show-toplevel)" = "$workspace"
test "$(git -C "$workspace" rev-parse --path-format=absolute --git-common-dir)" = "$repository/.git"
test -f "$workspace/.git"
test "$(git -C "$workspace" branch --show-current)" = fixture-linked
printf '%s\n' 'The project is a linked Git worktree on the dedicated Windows-backed mount.'
exec python3 -B "$stage/observer.py" --claude "$stage/claude/claude" --rounds 2 \
    --drvfs-workspace "$workspace" "$windows_root"
WORKTREE
DRVFS
then
    echo 'The isolated DrvFS workspace verification did not complete.' >&2
    exit 1
fi
