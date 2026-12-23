"""Client for the restricted container HTTPS certificate service."""
import json
import socket
import subprocess


def apply_container_certificate(payload: str) -> subprocess.CompletedProcess:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(50)
        connection.connect("/run/openvpn-manager/tls-control.sock")
        connection.sendall((payload + "\n").encode())
        with connection.makefile("rb") as stream:
            response = json.loads(stream.readline(2_200_001))
    return subprocess.CompletedProcess([], int(response["returncode"]), response["stdout"], "")
