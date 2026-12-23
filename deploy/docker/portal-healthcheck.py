#!/usr/bin/python3
import os
import ssl
from urllib.request import urlopen

try:
    if not os.path.exists("/run/openvpn-manager/tls-control.sock"):
        raise SystemExit(1)
    port = os.getenv("OPENVPN_MANAGER_INTERNAL_HTTPS_PORT", "443")
    with urlopen(f"https://127.0.0.1:{port}/api/health", timeout=3, context=ssl._create_unverified_context()) as response:
        raise SystemExit(0 if response.status == 200 else 1)
except Exception:
    raise SystemExit(1)
