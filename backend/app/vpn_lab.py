from __future__ import annotations

import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import stat
from uuid import UUID


PROJECT_ROOT = Path(__file__).resolve().parents[2]
EXPORTS_DIR = Path(os.getenv("OPENVPN_LAB_EXPORTS_DIR", str(PROJECT_ROOT / "lab" / "openvpn" / "exports")))
CONTROL_SOCKET_PATH = Path(
    os.getenv("OPENVPN_LAB_CONTROL_SOCKET", str(EXPORTS_DIR / "control.sock"))
)
COMMON_NAME_PATTERN = re.compile(r"^om-[a-f0-9]{32}$")
DNS_LABEL_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?$")


class LabControlError(RuntimeError):
    """Base error for the isolated OpenVPN lab control channel."""


class LabControlUnavailable(LabControlError):
    """Raised when the lab helper is not running or cannot be reached."""


class LabOperationFailed(LabControlError):
    """Raised when the lab helper rejects or fails a fixed operation."""


def common_name_for(client_id: UUID) -> str:
    return f"om-{client_id.hex}"


def profile_path_for(client_id: UUID) -> Path:
    return EXPORTS_DIR / f"{common_name_for(client_id)}.ovpn"


def validate_remote_host(value: str) -> str:
    host = value.strip()
    if not host or len(host) > 253 or any(char in host for char in "/\\?#@ "):
        raise ValueError("Indica una IP o un nombre DNS válido para el laboratorio.")
    try:
        address = ipaddress.ip_address(host)
        if address.version != 4:
            raise ValueError("El laboratorio actual requiere IPv4 o DNS.")
        return str(address)
    except ValueError:
        if ":" in host:
            raise ValueError("El laboratorio requiere una IP o un nombre DNS válido.")
        normalized = host.rstrip(".")
        labels = normalized.split(".")
        if not normalized or any(
            len(label) > 63 or not DNS_LABEL_PATTERN.fullmatch(label)
            for label in labels
        ):
            raise ValueError("Indica una IP o un nombre DNS válido para el laboratorio.")
        return normalized


def control_available() -> bool:
    try:
        return stat.S_ISSOCK(CONTROL_SOCKET_PATH.lstat().st_mode)
    except OSError:
        return False


def profile_exists(client_id: UUID) -> bool:
    try:
        return stat.S_ISREG(profile_path_for(client_id).lstat().st_mode)
    except OSError:
        return False


def _request(operation: str, client_id: UUID | None = None, remote_host: str | None = None, dns_servers: list[str] | None = None, routes: list[str] | None = None, internet_routing: str | None = None, auth_username: str | None = None, auth_password: str | None = None, confirm_disconnect: bool = False,
    tls_min_version: str | None = None, data_ciphers: list[str] | None = None,
    connect_timeout: int | None = None, connect_retry_interval: int | None = None,
    connect_retry_max: int | None = None, certificate_validity_mode: str | None = None,
    certificate_validity_days: int | None = None) -> dict[str, object]:
    request: dict[str, object] = {"operation": operation}
    if client_id is not None:
        common_name = common_name_for(client_id)
        if not COMMON_NAME_PATTERN.fullmatch(common_name):
            raise LabOperationFailed("Identificador de cliente inválido.")
        request["common_name"] = common_name
    elif operation not in {"status", "apply_policy"}:
        raise LabOperationFailed("La operación requiere un cliente válido.")
    if remote_host is not None:
        request["remote_host"] = validate_remote_host(remote_host)
    if dns_servers is not None:
        request["dns_servers"] = dns_servers
    if routes is not None:
        request["routes"] = routes
    if internet_routing is not None:
        request["internet_routing"] = internet_routing
    if confirm_disconnect:
        request["confirm_disconnect"] = True
    if auth_username is not None and auth_password is not None:
        request["auth_username"] = auth_username
        request["auth_password"] = auth_password
    if tls_min_version is not None:
        request["tls_min_version"] = tls_min_version
    if data_ciphers is not None:
        request["data_ciphers"] = data_ciphers
    if connect_timeout is not None:
        request["connect_timeout"] = connect_timeout
    if connect_retry_interval is not None:
        request["connect_retry_interval"] = connect_retry_interval
    if connect_retry_max is not None:
        request["connect_retry_max"] = connect_retry_max
    if certificate_validity_mode is not None:
        request["certificate_validity_mode"] = certificate_validity_mode
    if certificate_validity_days is not None:
        request["certificate_validity_days"] = certificate_validity_days

    response_bytes = bytearray()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(125)
            connection.connect(str(CONTROL_SOCKET_PATH))
            connection.sendall(json.dumps(request, separators=(",", ":")).encode() + b"\n")
            while len(response_bytes) <= 8192:
                chunk = connection.recv(4096)
                if not chunk:
                    break
                response_bytes.extend(chunk)
                if b"\n" in chunk:
                    break
    except (OSError, TimeoutError) as error:
        raise LabControlUnavailable(
            "El control del laboratorio OpenVPN no está disponible."
        ) from error

    if len(response_bytes) > 8192:
        raise LabOperationFailed("La respuesta del laboratorio supera el límite permitido.")
    line = bytes(response_bytes).split(b"\n", 1)[0]
    try:
        response = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise LabOperationFailed("El laboratorio devolvió una respuesta inválida.") from error
    if not isinstance(response, dict) or response.get("ok") is not True:
        message = response.get("message") if isinstance(response, dict) else None
        if not isinstance(message, str) or not message:
            message = "La operación del laboratorio no se completó."
        raise LabOperationFailed(message[:300])
    return response


def get_server_runtime_status() -> dict[str, object]:
    return _request("status")


def apply_server_policy(
    dns_servers: list[str],
    routes: list[str],
    internet_routing: str,
    confirm_disconnect: bool = False,
) -> dict[str, object]:
    return _request(
        "apply_policy",
        dns_servers=dns_servers,
        routes=routes,
        internet_routing=internet_routing,
        confirm_disconnect=confirm_disconnect,
    )


def issue_client(
    client_id: UUID,
    remote_host: str,
    dns_servers: list[str] | None = None,
    routes: list[str] | None = None,
    internet_routing: str = "split",
    auth_username: str | None = None,
    auth_password: str | None = None,
    tls_min_version: str = "1.2",
    data_ciphers: list[str] | None = None,
    connect_timeout: int = 120,
    connect_retry_interval: int = 5,
    connect_retry_max: int = 0,
    certificate_validity_mode: str = "days",
    certificate_validity_days: int = 365,
) -> dict[str, object]:
    return _request(
        "issue",
        client_id,
        remote_host,
        dns_servers=dns_servers or [],
        routes=routes or [],
        internet_routing=internet_routing,
        auth_username=auth_username,
        auth_password=auth_password,
        tls_min_version=tls_min_version,
        data_ciphers=data_ciphers or ["AES-256-GCM", "AES-128-GCM", "CHACHA20-POLY1305"],
        connect_timeout=connect_timeout,
        connect_retry_interval=connect_retry_interval,
        connect_retry_max=connect_retry_max,
        certificate_validity_mode=certificate_validity_mode,
        certificate_validity_days=certificate_validity_days,
    )


def refresh_client_profile(
    client_id: UUID,
    remote_host: str,
    tls_min_version: str = "1.2",
    data_ciphers: list[str] | None = None,
    connect_timeout: int = 120,
    connect_retry_interval: int = 5,
    connect_retry_max: int = 0,
) -> None:
    _request(
        "refresh_profile",
        client_id,
        remote_host=remote_host,
        tls_min_version=tls_min_version,
        data_ciphers=data_ciphers or ["AES-256-GCM", "AES-128-GCM", "CHACHA20-POLY1305"],
        connect_timeout=connect_timeout,
        connect_retry_interval=connect_retry_interval,
        connect_retry_max=connect_retry_max,
    )


def update_client_auth(
    client_id: UUID,
    username: str,
    password: str,
) -> dict[str, object]:
    return _request(
        "set_auth",
        client_id,
        auth_username=username,
        auth_password=password,
    )


def revoke_client(client_id: UUID) -> None:
    _request("revoke", client_id)
