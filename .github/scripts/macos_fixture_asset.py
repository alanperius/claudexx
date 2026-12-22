"""Inspect a prerequisite for isolated Claudexx tests. Never run the downloaded app."""

import gzip
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import plistlib
import re
import socket
import ssl
import stat
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit


REV = "666e1bdd27a0201e7a0b1fc5c9457d4ed68a20d3"
VERSION = "2.43.0"
RELEASE = 475990132
SNAPSHOT = "b94f5639b227c46b288efcfa2e9e8f783869c54c105ef355b8ae7411ac0a8853"
ARCHIVE = "tart.tar.gz"
CHECKSUM = "tart_2.43.0_checksums.txt"
ASSETS = {
    ARCHIVE: (857867308, 23602304, "5816bc7d7c292bea1255a0f6a394d3765b07fe776ed899cf8e8de4459a2c1411"),
    CHECKSUM: (857867318, 78, "1efd1aead769427a2ef2c8949c18ce13469d5000176b56c7631e9ebcac10f45e"),
}
PREFIX = "/openai/tart/releases/download/" + VERSION + "/"
TEAM = "9M2P8L4D89"
IDENTIFIER = "com.github.cirruslabs.tart"
REQUIREMENT = (
    '=anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists'
    ' and certificate leaf[field.1.2.840.113635.100.6.1.13] exists'
    f' and certificate leaf[subject.OU] = "{TEAM}" and identifier "{IDENTIFIER}"'
)
ENTITLEMENTS = {"com.apple.security.virtualization", "com.apple.vm.networking"}
BINARY = "tart.app/Contents/MacOS/tart"
CONTENTS = {
    BINARY, "tart.app/Contents/Info.plist", "tart.app/Contents/embedded.provisionprofile",
    "tart.app/Contents/Resources/UPW Tart.icns", "tart.app/Contents/Resources/Assets.car",
    "tart.app/Contents/_CodeSignature/CodeResources", "LICENSE",
}
MAX_RAW = 192 * 1024 * 1024


def check(ok):
    if not ok:
        raise ValueError("unverified")


class CheckFailure(Exception):
    pass


def reason(error):
    if isinstance(error, CheckFailure):
        return error.args[0]
    for cls, name in ((ssl.SSLCertVerificationError, "tls-certificate"), (ssl.SSLError, "tls"),
                      (socket.timeout, "timeout"), (TimeoutError, "timeout"), (socket.gaierror, "dns"),
                      (ConnectionError, "connection"), (http.client.HTTPException, "http-protocol"),
                      (UnicodeDecodeError, "decode"), (json.JSONDecodeError, "json"),
                      (subprocess.TimeoutExpired, "tool-timeout"), (OSError, "os")):
        if isinstance(error, cls):
            return name
    return "unclassified"


def diagnostic(error):
    label = reason(error)
    closed = {"tls-certificate", "tls", "timeout", "dns", "connection", "http-protocol",
              "decode", "json", "tool-timeout", "os", "unclassified", "http-other",
              "http-403", "http-429", "http-404", "http-5xx",
              "content-encoding", "response-limit"}
    return label if label in closed else "unclassified"


def fetch(host, path, limit, redirect=False):
    conn = http.client.HTTPSConnection(host, timeout=30)
    try:
        conn.request("GET", path, headers={"User-Agent": "claudexx-macos-asset-check"})
        response = conn.getresponse()
        if response.status == 302 and redirect:
            dest = urlsplit(response.getheader("Location"))
            check(dest.scheme == "https" and dest.netloc == "release-assets.githubusercontent.com"
                  and dest.path.startswith("/github-production-release-asset/454359710/")
                  and not dest.fragment and dest.query)
            return fetch(dest.netloc, dest.path + "?" + dest.query, limit)
        if response.status != 200:
            if response.status in (403, 429):
                raise CheckFailure("http-" + str(response.status))
            if response.status == 404:
                raise CheckFailure("http-404")
            raise CheckFailure("http-5xx" if 500 <= response.status <= 599 else "http-other")
        if response.getheader("Content-Encoding"):
            raise CheckFailure("content-encoding")
        data = response.read(limit + 1)
        if len(data) > limit:
            raise CheckFailure("response-limit")
        return data
    finally:
        conn.close()


def metadata(release, tag):
    check(release["id"] == RELEASE and release["tag_name"] == VERSION and release["draft"] is False
          and release["prerelease"] is False
          and release["html_url"] == "https://github.com/openai/tart/releases/tag/" + VERSION)
    check(tag["ref"] == "refs/tags/" + VERSION and tag["object"]["type"] == "commit"
          and tag["object"]["sha"] == REV)
    check(len(release["assets"]) == len(ASSETS) and {a["name"] for a in release["assets"]} == ASSETS.keys())
    for item in release["assets"]:
        name = item["name"]
        uid, size, digest = ASSETS[name]
        check((item["id"], item["size"], item["digest"], item["state"]) == (uid, size, "sha256:" + digest, "uploaded")
              and item["browser_download_url"] == "https://github.com" + PREFIX + name)


def download(name):
    _, size, digest = ASSETS[name]
    data = fetch("github.com", PREFIX + name, size, redirect=True)
    check(len(data) == size and hashlib.sha256(data).hexdigest() == digest)
    return data


def unpack(data, root):
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as decoded:
        raw = decoded.read(MAX_RAW + 1)
    check(len(raw) <= MAX_RAW)
    seen = set()
    pax = xattrs = False
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        for member in archive:
            pax |= bool(member.pax_headers)
            xattrs |= any(k.startswith(("SCHILY.xattr.", "LIBARCHIVE.xattr.")) for k in member.pax_headers)
            name = member.name
            check(name in CONTENTS and name not in seen and member.type in (tarfile.REGTYPE, tarfile.AREGTYPE)
                  and member.sparse is None and 0 < member.size <= MAX_RAW and not member.linkname
                  and not (member.mode & 0o7000))
            seen.add(name)
            with archive.extractfile(member) as stream:
                contents = stream.read(member.size + 1)
            check(len(contents) == member.size)
            dest = root / name
            dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            check(dest.parent.resolve(strict=True) == dest.parent)
            with dest.open("xb") as target:
                target.write(contents)
            if name == BINARY:
                check(member.mode & 0o100)
                dest.chmod(0o700)
            check(dest.resolve(strict=True) == dest and dest.stat().st_nlink == 1)
    check(seen == CONTENTS)
    print("archive member pax", pax, "recognized xattr keys", xattrs, flush=True)
    return root / "tart.app"


def tool(argv):
    check(argv[0] in ("/usr/bin/xcrun", "/usr/bin/codesign", "/usr/bin/lipo"))
    result = subprocess.run(argv, capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    check(result.returncode == 0 and len(result.stdout) + len(result.stderr) <= 65536)
    return result.stdout, result.stderr


def signature(app, arch):
    sign = ["/usr/bin/codesign", "-a", arch]
    print(arch, "stage signature", flush=True)
    tool(sign + ["--verify", "--strict", "-R", REQUIREMENT, app])
    _, text = tool(sign + ["--display", "--verbose=4", app])
    fields = text.decode().splitlines()
    check("TeamIdentifier=" + TEAM in fields and "Identifier=" + IDENTIFIER in fields)
    check(any(re.search(r"^CodeDirectory .*flags=0x[0-9a-f]+\([^)]*\bruntime\b", line) for line in fields))
    print(arch, "stage entitlements", flush=True)
    plist, _ = tool(sign + ["--display", "--xml", "--entitlements=-", app])
    rights = plistlib.loads(plist)
    check(isinstance(rights, dict) and set(rights) == ENTITLEMENTS and all(value is True for value in rights.values()))


def unique(items):
    result = {}
    for key, value in items:
        check(key not in result)
        result[key] = value
    return result


def snapshot(path):
    check(path.resolve(strict=True) == path and path.is_file())
    with path.open("rb") as stream:
        raw = stream.read(4097)
    check(len(raw) <= 4096 and hashlib.sha256(raw).hexdigest() == SNAPSHOT)
    info = json.loads(raw, object_pairs_hook=unique)
    check(info["repository_id"] == 454359710 and set(info) == {"repository_id", "release", "tag"})
    check(raw == (json.dumps(info, indent=2, sort_keys=True) + "\n").encode())
    metadata(info["release"], info["tag"])


def verify_ref(work):
    env = {"HOME": str(work), "TMPDIR": str(work), "PATH": "/usr/bin:/bin", "LC_ALL": "C",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": "https",
           "GIT_CEILING_DIRECTORIES": str(work.parent), "GIT_TERMINAL_PROMPT": "0"}
    ref = "refs/tags/2.43.0"
    args = ["/usr/bin/git", "-c", "credential.helper=", "-c", "http.followRedirects=false",
            "ls-remote", "--refs", "--exit-code", "https://github.com/openai/tart.git", ref]
    result = subprocess.run(args, cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    check(result.returncode == 0 and not result.stderr and result.stdout == (REV + "\t" + ref + "\n").encode())


def assessment(args):
    check(args[0] in ("/usr/bin/xcrun", "/usr/bin/codesign", "/usr/sbin/spctl"))
    try:
        result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=50)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return diagnostic(exc), []
    rc = result.returncode
    code = "exit-" + str(rc) if 0 <= rc <= 255 else "abnormal"
    if len(result.stdout) + len(result.stderr) > 65536:
        return code + "-oversize", []
    return code, result.stdout.splitlines() + result.stderr.splitlines()


def validate_copy(app):
    # The extraction above writes regular file bytes without restoring xattrs.
    code, lines = assessment(["/usr/bin/xcrun", "stapler", "validate", app])
    path = os.fsencode(app)
    missing = path + b" does not have a ticket stapled to it."
    label = "inconclusive"
    if code == "exit-0":
        label = "verified"
    elif code in ("exit-65", "exit-66") and lines.count(missing) == 1:
        accepted = {missing, b"Processing: " + path,
                    b"The validate action failed! Error " + code[5:].encode() + b"."}
        if len(set(lines)) == len(lines) and set(lines) <= accepted:
            label = "missing-on-copy"
    print("ticket reconstructed-copy", code, label, flush=True)
    return code == "exit-0"


def inspect_tickets(app):
    stapled = validate_copy(app)
    # These are separate online and local policy observations. Never staple or run the app.
    online = []
    for arch in ("arm64", "x86_64"):
        code, _ = assessment(["/usr/bin/codesign", "-a", arch, "--verify", "--strict",
                              "--check-notarization", "-R", REQUIREMENT, app])
        print(arch, "online notarization check", code, flush=True)
        online.append(code == "exit-0")
    code, lines = assessment(["/usr/sbin/spctl", "--assess", "--type", "execute", "--verbose=4",
                              "--ignore-cache", "--no-cache", app])
    sources = [line for line in lines if line.lstrip().startswith(b"source=")]
    accepted = code == "exit-0" and sources == [b"source=Notarized Developer ID"]
    print("ticket assessment", code, "notarized" if accepted else "inconclusive", flush=True)
    check(all(online) and accepted)
    return stapled


# The only app invocation in the interface check is 'run --help' with no VM name.
POLICY = """(version 1)
(allow default)
(deny network*)
(deny file-read* (subpath "/Users") (subpath "/private/var/root") (literal (param "CANARY")))
(deny file-write*)
(allow file-write* (subpath (param "PROFILE")))
(deny process-fork)
(deny process-exec)
(allow process-exec (literal (param "TARGET")))
(deny mach-lookup (global-name "com.apple.pasteboard.1"))
"""

PREFLIGHT = """
import ctypes, errno, os, socket, sys
assert sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.optimize == 0
assert list(map(int, sys.argv[4:])) == list(sys.version_info[:3])
buf = ctypes.create_string_buffer(4096)
size = ctypes.c_uint32(len(buf))
get_image = ctypes.CDLL(None)._NSGetExecutablePath
get_image.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
get_image.restype = ctypes.c_int
assert get_image(buf, ctypes.byref(size)) == 0 and os.path.isabs(buf.value)
assert os.path.realpath(os.fsdecode(buf.value)) == sys.argv[3]
assert os.geteuid() == os.getuid() != 0
assert not set(os.environ).intersection({'TRACEPARENT','SSH_AUTH_SOCK','GITHUB_TOKEN','GH_TOKEN'})
for op in ('rb','ab'):
    try:
        with open(sys.argv[1], op):
            pass
    except PermissionError:
        continue
    raise AssertionError
with socket.socket() as test:
    test.settimeout(1)
    assert test.connect_ex(('127.0.0.1',int(sys.argv[2]))) in (errno.EPERM, errno.EACCES)
try:
    child = os.posix_spawn('/usr/bin/true', ['/usr/bin/true'], {})
except PermissionError:
    pass
else:
    os.waitpid(child, 0)
    raise AssertionError
print("limited")
"""


def limited(args, env, cwd):
    import selectors
    import time
    deadline = time.monotonic() + 15
    child = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, close_fds=True)
    try:
        out, err = bytearray(), bytearray()
        with selectors.DefaultSelector() as streams:
            for stream, buf in ((child.stdout, out), (child.stderr, err)):
                streams.register(stream, selectors.EVENT_READ, buf)
            while streams.get_map():
                left = deadline - time.monotonic()
                check(left > 0)
                ready = streams.select(left)
                check(ready)
                for key, _ in ready:
                    block = os.read(key.fd, 8192)
                    if block:
                        key.data.extend(block)
                        check(len(out) + len(err) <= 65536)
                    else:
                        streams.unregister(key.fileobj)
        rc = child.wait(timeout=max(0, deadline - time.monotonic()))
        print("interface child reaped", "exit-zero" if rc == 0 else "failed", flush=True)
        check(rc == 0 and not err)
        return bytes(out)
    finally:
        try:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
        finally:
            child.stdout.close()
            child.stderr.close()


def package_snapshot(work):
    expected = {work / p for p in CONTENTS}
    folders = {d for p in expected for d in p.parents if work in d.parents}
    result = {}
    for folder in folders | {work}:
        st = folder.lstat()
        check(stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid())
        check(set(folder.iterdir()) == {p for p in expected | folders if p.parent == folder})
        result[folder] = (st.st_dev, st.st_ino, st.st_mode)
    for path in expected:
        st = path.lstat()
        check(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == os.getuid()
              and 0 < st.st_size <= MAX_RAW and path.resolve(strict=True) == path)
        result[path] = (st.st_dev, st.st_ino, st.st_mode, st.st_mtime_ns, hashlib.sha256(path.read_bytes()).digest())
    return result


def help_options(data):
    lines = data.decode("utf-8").splitlines()
    check(lines.count("OPTIONS:") == 1 and sum(line.startswith("USAGE: tart run ") for line in lines) == 1)
    options = lines[lines.index("OPTIONS:") + 1:]
    for name in ("no-graphics", "no-audio", "no-clipboard", "no-keyboard",
                 "no-pointer", "no-usb-accessories", "disk", "net-fd"):
        matches = [line for line in options if re.match(r"^  --" + name + r"(?:\s|$)", line)]
        check(len(matches) == 1)
        if name in ("disk", "net-fd"):
            check(matches[0].startswith("  --" + name + " <"))
        else:
            check(matches[0] == "  --" + name or matches[0].startswith("  --" + name + "  "))


def python_image():
    import ctypes
    buf = ctypes.create_string_buffer(4096)
    size = ctypes.c_uint32(len(buf))
    get_image = ctypes.CDLL(None)._NSGetExecutablePath
    get_image.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    get_image.restype = ctypes.c_int
    check(get_image(buf, ctypes.byref(size)) == 0)
    path = Path(os.fsdecode(buf.value))
    check(path.is_absolute())
    return path.resolve(strict=True)


def preflight_target(launcher, image):
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    if image != launcher:
        check(launcher.parts[-5:] in (
            (fw, "Versions", version, "bin", "python" + version)
            for fw in ("Python.framework", "Python3.framework")))
        check(image == launcher.parents[1] / "Resources/Python.app/Contents/MacOS/Python")
    check(image.is_absolute() and image.resolve(strict=True) == image)
    st = image.lstat()
    check(stat.S_ISREG(st.st_mode) and not st.st_mode & 0o022 and os.access(image, os.X_OK))
    return image


def check_help(work, before):
    check(package_snapshot(work) == before)
    print("stage interface preflight", flush=True)
    with tempfile.TemporaryDirectory(dir=work.parent) as tmp:
        base = Path(tmp)
        profile = base / "profile"
        profile.mkdir(mode=0o700)
        env = {"HOME": str(profile), "CFFIXED_USER_HOME": str(profile), "LC_ALL": "C",
               "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "TMPDIR": str(profile / "tmp"),
               "TART_HOME": str(profile / "tart")}
        for name in ("tart", "tmp"):
            (profile / name).mkdir(mode=0o700)
        canary = base / "outside"
        canary.write_bytes(b"control")
        check(canary.read_bytes() == b"control")
        def command(target):
            return ["/usr/bin/sandbox-exec", "-D", "CANARY=" + str(canary),
                    "-D", "PROFILE=" + str(profile), "-D", "TARGET=" + str(target), "-p", POLICY, target]
        python = preflight_target(Path(sys.executable).resolve(strict=True), python_image())
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            args = command(python) + ["-IB", "-c", PREFLIGHT, canary, str(listener.getsockname()[1]),
                                      str(python), *map(str, sys.version_info[:3])]
            check(limited(args, env, profile) == b"limited\n")
        check(canary.read_bytes() == b"control" and not list((profile / "tart").iterdir()))
        check(package_snapshot(work) == before)
        print("stage interface help", flush=True)
        try:
            blob = limited(command(work / BINARY) + ["run", "--help"], env, profile)
            help_options(blob)
            check(not (profile / "tart/vms").exists())
            print("interface eight option declarations verified", flush=True)
        finally:
            check(canary.read_bytes() == b"control" and package_snapshot(work) == before)
            print("interface files unchanged", flush=True)


def verify(work):
    print("stage pinned public release snapshot", flush=True)
    snapshot(Path(__file__).resolve().with_suffix(".json"))
    print("stage live Git tag", flush=True)
    verify_ref(work)
    print("stage download", flush=True)
    sums = download(CHECKSUM)
    check(sums == (ASSETS[ARCHIVE][2] + "  " + ARCHIVE + "\n").encode())
    print("checksum verified", flush=True)
    data = download(ARCHIVE)
    print("digests verified", flush=True)
    app = unpack(data, work)
    print("archive verified", flush=True)
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    check(info["CFBundleIdentifier"] == IDENTIFIER and info["CFBundleExecutable"] == "tart"
          and info["CFBundlePackageType"] == "APPL" and info["CFBundleShortVersionString"] == VERSION)
    archs, _ = tool(["/usr/bin/lipo", "-archs", work / BINARY])
    check(sorted(archs.split()) == [b"arm64", b"x86_64"])
    print("bundle and architectures verified", flush=True)
    before = package_snapshot(work)
    for arch in ("arm64", "x86_64"):
        signature(app, arch)
        print(arch, "signature runtime and entitlements verified", flush=True)
    print("stage stapled ticket", flush=True)
    stapled = inspect_tickets(app)
    check_help(work, before)
    check(stapled)
    print("ticket verified", flush=True)


if __name__ == "__main__":
    try:
        os.umask(0o077)
        parent = Path(os.environ["TMPDIR"]).resolve(strict=True)
        check(parent == Path(os.environ["HOME"]).resolve(strict=True) and not list(parent.iterdir())
              and parent.stat().st_uid == os.getuid() and stat.S_IMODE(parent.stat().st_mode) == 0o700)
        with tempfile.TemporaryDirectory(dir=parent) as tmp:
            os.environ["HOME"] = tmp
            os.environ["TMPDIR"] = tmp
            verify(Path(tmp))
    except Exception as error:
        print("asset check incomplete", diagnostic(error), flush=True)
        sys.exit(1)
