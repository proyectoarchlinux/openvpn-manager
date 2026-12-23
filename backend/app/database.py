"""Shared database location for the API and authentication module."""
import os
from pathlib import Path

DEFAULT_DATABASE_PATH = Path(__file__).resolve().parent.parent / "data" / "openvpn_manager_dev.sqlite3"
DATABASE_PATH = Path(os.getenv("OPENVPN_MANAGER_DB_PATH") or DEFAULT_DATABASE_PATH).expanduser()
