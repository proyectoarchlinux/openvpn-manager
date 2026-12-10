#!/usr/bin/python3
from urllib.request import urlopen

try:
    with urlopen("http://127.0.0.1/api/health", timeout=3) as response:
        raise SystemExit(0 if response.status == 200 else 1)
except Exception:
    raise SystemExit(1)
