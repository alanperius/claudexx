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
API = "/repositories/454359710"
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
              "http-403", "http-429", "http-404", "http-5xx", "http-403-empty-quota",
              "http-429-empty-quota", "content-encoding", "response-limit", "metadata-shape",
              "metadata-mismatch"}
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
                exhausted = host == "api.github.com" and response.getheader("X-RateLimit-Remaining") == "0"
                raise CheckFailure("http-" + str(response.status) + ("-empty-quota" if exhausted else ""))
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
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        for member in archive:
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


def verify(work):
    print("stage metadata", flush=True)
    print("stage release API", flush=True)
    release = json.loads(fetch("api.github.com", API + "/releases/tags/" + VERSION, 65536))
    print("stage tag API", flush=True)
    tag = json.loads(fetch("api.github.com", API + "/git/ref/tags/" + VERSION, 16384))
    print("stage metadata comparison", flush=True)
    try:
        metadata(release, tag)
    except (TypeError, KeyError) as error:
        raise CheckFailure("metadata-shape") from error
    except ValueError as error:
        raise CheckFailure("metadata-mismatch") from error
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
    for arch in ("arm64", "x86_64"):
        signature(app, arch)
        print(arch, "signature runtime and entitlements verified", flush=True)
    print("stage stapled ticket", flush=True)
    tool(["/usr/bin/xcrun", "stapler", "validate", app])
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
