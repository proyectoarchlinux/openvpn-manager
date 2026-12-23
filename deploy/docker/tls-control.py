#!/usr/bin/python3
"""Restricted certificate application socket for the portal container."""
import json
import os
import socket
import socketserver
import stat
import struct
import subprocess

SOCKET_PATH = "/run/openvpn-manager/tls-control.sock"
HELPER = "/usr/local/sbin/openvpn-manager-ssl-apply"
MAX_REQUEST = 2_200_000


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(50)
        try:
            credentials = self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
            _, uid, _ = struct.unpack("3i", credentials)
            if uid != 568:
                return
            line = self.rfile.readline(MAX_REQUEST + 1)
            if len(line) > MAX_REQUEST or not line.endswith(b"\n"):
                return
            payload = json.loads(line)
            if set(payload) != {"certificate_pem", "private_key_pem", "dry_run"} or payload["dry_run"] is not False:
                return
            result = subprocess.run([HELPER], input=json.dumps(payload), text=True, capture_output=True, timeout=45)
            response = {"returncode": result.returncode, "stdout": result.stdout}
        except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
            response = {"returncode": 1, "stdout": "{}"}
        try:
            self.wfile.write((json.dumps(response) + "\n").encode())
        except OSError:
            pass


def main():
    if os.path.lexists(SOCKET_PATH):
        if not stat.S_ISSOCK(os.lstat(SOCKET_PATH).st_mode):
            raise RuntimeError("Unexpected TLS control socket path")
        os.unlink(SOCKET_PATH)
    with socketserver.UnixStreamServer(SOCKET_PATH, Handler) as server:
        os.chown(SOCKET_PATH, 0, 568)
        os.chmod(SOCKET_PATH, 0o660)
        server.serve_forever()


if __name__ == "__main__":
    main()
