import errno
import os
import platform
import socket
import subprocess
import sys

assert os.geteuid() != 0 and platform.machine() == "arm64"
def denied(action):
    try:
        action()
    except OSError as error:
        assert error.errno in {errno.EPERM, errno.EACCES}
    else:
        raise AssertionError("Expected the fixture sandbox to deny this operation.")

denied(lambda: subprocess.run([sys.argv[1]], capture_output=True, check=True, timeout=3))
with socket.socket() as connection:
    connection.settimeout(1)
    denied(lambda: connection.connect(("192.0.2.1", 9)))
with socket.socket() as server:
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    with socket.create_connection(server.getsockname(), timeout=1) as client:
        with server.accept()[0] as peer:
            client.sendall(b"fixture")
            assert peer.recv(7) == b"fixture"
print("ARM64 sandbox passed executable and external connection denials with working loopback.")
