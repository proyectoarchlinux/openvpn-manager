#!/usr/bin/python3
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sys


AUTH_PATH = Path("/var/lib/openvpn/pki/client-auth")
COMMON_NAME_PATTERN = re.compile(r"^om-[a-f0-9]{32}$")
AUTH_HASH_ITERATIONS = 310000


def main() -> int:
    if len(sys.argv) != 2:
        return 1
    common_name = os.environ.get("common_name", "")
    if not COMMON_NAME_PATTERN.fullmatch(common_name):
        return 1

    try:
        lines = Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return 1
    username = lines[0] if lines else ""
    password = lines[1] if len(lines) > 1 else ""
    record_path = AUTH_PATH / f"{common_name}.json"

    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return 0 if not username and not password else 1
    except (OSError, UnicodeError, json.JSONDecodeError):
        return 1

    if not username or not password or not isinstance(record, dict):
        return 1
    try:
        expected_username = record["username"]
        iterations = record["iterations"]
        salt = bytes.fromhex(record["salt"])
        expected_hash = bytes.fromhex(record["hash"])
        if (
            record.get("version") != 1
            or not isinstance(expected_username, str)
            or not isinstance(iterations, int)
            or iterations != AUTH_HASH_ITERATIONS
            or len(salt) != 16
            or len(expected_hash) != 32
        ):
            return 1
    except (KeyError, TypeError, ValueError):
        return 1

    if not hmac.compare_digest(username.encode("utf-8"), expected_username.encode("utf-8")):
        return 1
    candidate = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, AUTH_HASH_ITERATIONS
    )
    return 0 if hmac.compare_digest(candidate, expected_hash) else 1


if __name__ == "__main__":
    raise SystemExit(main())
