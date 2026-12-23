#!/usr/bin/python3
"""Seed a new Docker/TrueNAS install once; never overwrite existing portal data."""
from contextlib import closing
from datetime import datetime, timezone
import os

from app.auth import create_initial_admin, has_users
from app.main import ServerConfig, open_database


def csv_values(name: str, default: str = "") -> list[str]:
    return [value.strip() for value in os.getenv(name, default).split(",") if value.strip()]


def make_config() -> ServerConfig:
    return ServerConfig(
        server_name=os.getenv("OPENVPN_MANAGER_SERVER_NAME", "Servidor individual"),
        public_host=os.getenv("OPENVPN_MANAGER_PUBLIC_HOST", "").strip(),
        protocol=os.getenv("OPENVPN_LAB_PROTOCOL", "udp").lower(),
        port=int(os.getenv("OPENVPN_LAB_PORT", "1194")),
        vpn_network=os.getenv("OPENVPN_LAB_NETWORK", "10.8.0.0/24"),
        dns_servers=csv_values("OPENVPN_MANAGER_INITIAL_DNS_SERVERS"),
        routes=csv_values("OPENVPN_MANAGER_INITIAL_ROUTES"),
        internet_routing=os.getenv("OPENVPN_MANAGER_INITIAL_INTERNET_ROUTING", "split"),
        authentication=os.getenv("OPENVPN_MANAGER_INITIAL_AUTHENTICATION", "certificate_only"),
        tls_min_version=os.getenv("OPENVPN_MANAGER_INITIAL_TLS_MIN_VERSION", "1.2"),
        data_ciphers=csv_values("OPENVPN_MANAGER_INITIAL_DATA_CIPHERS", "AES-256-GCM,AES-128-GCM,CHACHA20-POLY1305"),
        connect_timeout=int(os.getenv("OPENVPN_MANAGER_INITIAL_CONNECT_TIMEOUT", "120")),
        connect_retry_interval=int(os.getenv("OPENVPN_MANAGER_INITIAL_RETRY_INTERVAL", "5")),
        connect_retry_max=int(os.getenv("OPENVPN_MANAGER_INITIAL_RETRY_MAX", "0")),
    )


def main() -> None:
    username = os.getenv("OPENVPN_MANAGER_BOOTSTRAP_ADMIN_USERNAME", "").strip()
    password = os.getenv("OPENVPN_MANAGER_BOOTSTRAP_ADMIN_PASSWORD", "")
    if bool(username) != bool(password):
        raise SystemExit("Configura juntos el usuario y la contraseña inicial del administrador.")

    config = make_config()
    serialized = config.model_dump_json()
    now = datetime.now(timezone.utc).isoformat()
    with closing(open_database()) as connection:
        with connection:
            config_exists = connection.execute("SELECT 1 FROM server_config WHERE id = 1").fetchone()
            if config_exists is None:
                connection.execute(
                    "INSERT INTO server_config (id, config_json, updated_at) VALUES (1, ?, ?)",
                    (serialized, now),
                )
                connection.execute(
                    "INSERT INTO server_config_events (event_type, actor, created_at) VALUES ('server_config.saved', 'installation', ?)",
                    (now,),
                )

    created_admin = False
    if username and password and not has_users():
        create_initial_admin(username, password)
        created_admin = True

    if created_admin:
        with closing(open_database()) as connection, connection:
            connection.execute(
                "INSERT INTO server_config_active (id, config_json, applied_at, applied_by) VALUES (1, ?, ?, 'installation') "
                "ON CONFLICT(id) DO NOTHING",
                (serialized, now),
            )
            connection.execute(
                "UPDATE portal_initial_setup SET vpn_configured = 1, completed_at = ?, updated_at = ? WHERE id = 1",
                (now, now),
            )
            connection.execute(
                "INSERT INTO server_config_events (event_type, actor, created_at) VALUES ('server_config.activated', 'installation', ?)",
                (now,),
            )


if __name__ == "__main__":
    main()
