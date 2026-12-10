from contextlib import closing
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, SecretStr, field_validator

from app.lab_listener import LabListenerUnavailable, reconfigure_lab_listener
from app.auth import (
    current_user, initialize_auth_schema, record_audit, require_csrf, require_roles, router as auth_router,
)
from app.vpn_lab import (
    LabControlError,
    LabControlUnavailable,
    common_name_for,
    issue_client as issue_lab_client,
    refresh_client_profile as refresh_lab_client_profile,
    profile_exists,
    profile_path_for,
    revoke_client as revoke_lab_client,
    validate_remote_host as validate_lab_remote_host,
    update_client_auth as update_lab_client_auth,
    get_server_runtime_status as get_lab_runtime_status,
    apply_server_policy as apply_lab_server_policy,
)

DATABASE_PATH = Path(os.getenv("OPENVPN_MANAGER_DB_PATH", str(Path(__file__).resolve().parent.parent / "data" / "openvpn_manager_dev.sqlite3")))

API_DOCS_ENABLED = os.getenv("OPENVPN_MANAGER_API_DOCS", "false").strip().lower() in {"1", "true", "yes"}
app = FastAPI(
    title="OpenVPN Manager API",
    version="0.1.0",
    description="API for managing the OpenVPN Manager portal and server.",
    docs_url="/docs" if API_DOCS_ENABLED else None,
    redoc_url=None,
    openapi_url="/openapi.json" if API_DOCS_ENABLED else None,
)


class ClientCreate(BaseModel):
    name: str = Field(
        min_length=1,
        max_length=64,
        description="Nombre descriptivo del registro de cliente.",
        examples=["portatil-daniel"],
    )
    use_password_auth: bool = False
    username: str | None = Field(default=None, max_length=64)
    password: SecretStr | None = Field(default=None, repr=False)
    certificate_validity_mode: Literal["days", "indefinite"] = "days"
    certificate_validity_days: int = Field(default=365, ge=1, le=36500)


class PortalTlsUpdate(BaseModel):
    certificate_pem: str = Field(min_length=100, max_length=1_048_576)
    private_key_pem: SecretStr = Field(min_length=100, max_length=1_048_576)


class ClientRecord(BaseModel):
    id: UUID
    name: str
    state: Literal["registered"] = "registered"
    mode: Literal["development"] = "development"
    created_at: datetime
    username_auth_enabled: bool = False
    username: str | None = None
    certificate_validity_mode: Literal["days", "indefinite"] | None = None
    certificate_validity_days: int | None = None
    certificate_expires_at: datetime | None = None


class ClientEventRecord(BaseModel):
    id: str
    client_id: UUID
    event_type: Literal["client.registered", "client.deleted", "client.profile_issued", "client.profile_revoked", "client.credentials_updated"]
    actor: str
    created_at: datetime
    client_name: str | None = None

class ClientCredentialsUpdate(BaseModel):

    username: str = Field(min_length=1, max_length=64)
    password: SecretStr = Field(repr=False)

    @field_validator("username")
    @classmethod
    def validate_auth_username(cls, value: str) -> str:
        value = value.strip()
        if not value or len(value) > 64 or any(
            ord(char) < 32 or ord(char) == 127 for char in value
        ):
            raise ValueError("Indica un usuario válido de hasta 64 caracteres.")
        return value

    @field_validator("password")
    @classmethod
    def validate_auth_password(cls, value: SecretStr) -> SecretStr:
        password = value.get_secret_value()
        if not 12 <= len(password) <= 128 or any(
            ord(char) < 32 or ord(char) == 127 for char in password
        ):
            raise ValueError(
                "La contraseña debe tener entre 12 y 128 caracteres y no incluir saltos de línea."
            )
        return value


class ClientCredentialsUpdateResult(BaseModel):
    client: ClientRecord
    session_terminated: bool | None


class ClientProfilePreview(BaseModel):
    client_id: UUID
    client_name: str
    server_config_saved: bool
    server_name: str
    public_host: str
    port: int
    protocol: Literal["udp", "tcp"]
    vpn_network: str
    dns_servers: list[str]
    routes: list[str]
    authentication: Literal["certificate_only", "certificate_and_password"]
    certificate_status: Literal["not_issued", "active", "revoked"]
    profile_available: bool
    blockers: list[str]
    server_config_active: bool = False


class ServerConfig(BaseModel):
    server_name: str = Field(default="Servidor individual", min_length=1, max_length=64)
    public_host: str = Field(default="", max_length=253)
    protocol: Literal["udp", "tcp"] = "udp"
    port: int = Field(default=1194, ge=1, le=65535)
    vpn_network: str = Field(default="")
    dns_servers: list[str] = Field(default_factory=list, max_length=8)
    routes: list[str] = Field(default_factory=list, max_length=32)
    internet_routing: Literal["split", "full_tunnel"] = "split"
    authentication: Literal["certificate_only", "certificate_and_password"] = "certificate_only"
    tls_min_version: Literal["1.2", "1.3"] = "1.2"
    data_ciphers: list[Literal["AES-256-GCM", "AES-128-GCM", "CHACHA20-POLY1305"]] = Field(
        default_factory=lambda: ["AES-256-GCM", "AES-128-GCM", "CHACHA20-POLY1305"],
        min_length=1,
        max_length=3,
    )
    connect_timeout: int = Field(default=120, ge=5, le=120)
    connect_retry_interval: int = Field(default=5, ge=1, le=60)
    connect_retry_max: int = Field(default=0, ge=0, le=600)

    @field_validator("data_ciphers")
    @classmethod
    def validate_unique_data_ciphers(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("No se puede repetir un cifrado.")
        return values

    @field_validator("server_name")
    @classmethod
    def clean_server_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("El nombre del servidor no puede estar vacio.")
        return value

    @field_validator("public_host")
    @classmethod
    def validate_public_host(cls, value: str) -> str:
        value = value.strip()
        if not value:
            return value
        if "://" in value or any(char in value for char in "/\\?#@ "):
            raise ValueError("Usa solo una direccion IP o un nombre DNS, sin protocolo ni ruta.")
        try:
            ipaddress.ip_address(value)
            return value
        except ValueError:
            host = value.rstrip(".")
            labels = host.split(".")
            valid_label = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?$")
            if len(host) > 253 or not labels or any(not valid_label.fullmatch(label) or len(label) > 63 for label in labels):
                raise ValueError("Introduce una IP valida o un nombre DNS valido.")
            return host

    @field_validator("vpn_network")
    @classmethod
    def validate_vpn_network(cls, value: str) -> str:
        value = value.strip()
        if not value:
            return value
        try:
            return str(ipaddress.ip_network(value, strict=False))
        except ValueError as error:
            raise ValueError("La red VPN debe usar formato CIDR, por ejemplo 10.8.0.0/24.") from error

    @field_validator("dns_servers")
    @classmethod
    def validate_dns_servers(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        for value in values:
            try:
                normalized.append(str(ipaddress.ip_address(value.strip())))
            except ValueError as error:
                raise ValueError("Cada DNS debe ser una direccion IP valida.") from error
        return list(dict.fromkeys(normalized))

    @field_validator("routes")
    @classmethod
    def validate_routes(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        for value in values:
            try:
                normalized.append(str(ipaddress.ip_network(value.strip(), strict=False)))
            except ValueError as error:
                raise ValueError("Cada ruta debe usar una red valida en formato CIDR.") from error
        return list(dict.fromkeys(normalized))


class ServerConfigState(BaseModel):
    config: ServerConfig = Field(default_factory=ServerConfig)
    saved: bool = False
    updated_at: datetime | None = None
    active_config: ServerConfig | None = None
    applied_at: datetime | None = None
    applied_by: str | None = None


class ApplyServerConfigRequest(BaseModel):
    confirm_disconnect: bool = False


class DockerContainerStatus(BaseModel):
    name: str
    service: str | None = None
    image: str | None = None
    state: str
    health: str | None = None
    started_at: str | None = None
    ports: list[str] = Field(default_factory=list)


class ConnectedClientStatus(BaseModel):
    profile_name: str
    vpn_address: str | None = None
    source_address: str | None = None
    connected_since: str | None = None


class ServerRuntimeStatus(BaseModel):
    available: bool
    listener_protocol: str | None = None
    listener_port: int | None = None
    vpn_network: str | None = None
    listener_reconfiguration_ready: bool = False
    active_clients: int | None = None
    connected_clients: list[ConnectedClientStatus] = Field(default_factory=list)
    pushed_dns_servers: list[str] = Field(default_factory=list)
    pushed_routes: list[str] = Field(default_factory=list)
    internet_routing: str = "split"
    openvpn_title: str | None = None
    checked_at: datetime
    message: str | None = None
    docker_available: bool = False
    containers: list[DockerContainerStatus] = Field(default_factory=list)
    container_status_source: Literal["docker", "control_socket"] | None = None


LAB_VPN_NETWORK = "10.77.0.0/24"


def lab_reconfiguration_ready() -> bool:
    return all(
        path.is_file()
        for path in (
            Path("/etc/systemd/system/openvpn-manager-lab-reconfigure.service"),
            Path("/etc/sudoers.d/openvpn-manager-lab"),
            Path("/usr/local/libexec/openvpn-manager-lab-reconfigure"),
        )
    ) and Path("/run/openvpn-manager").is_dir()


def lab_configuration_blockers(config: ServerConfig, saved: bool) -> list[str]:
    blockers: list[str] = []
    if not saved:
        blockers.append("Guarda primero la configuración del servidor.")
    if not config.public_host:
        blockers.append("Falta indicar la dirección IP o DNS de conexión.")
    else:
        try:
            validate_lab_remote_host(config.public_host)
        except ValueError:
            blockers.append("El servidor VPN admite una dirección IPv4 o un nombre DNS válido.")
    try:
        vpn_network = ipaddress.ip_network(config.vpn_network, strict=False)
        private_ranges = (
            ipaddress.ip_network("10.0.0.0/8"),
            ipaddress.ip_network("172.16.0.0/12"),
            ipaddress.ip_network("192.168.0.0/16"),
        )
        if vpn_network.version != 4 or not 16 <= vpn_network.prefixlen <= 29:
            blockers.append("La red VPN debe ser IPv4 privada entre /16 y /29.")
        elif not any(vpn_network.subnet_of(private) for private in private_ranges):
            blockers.append("La red VPN debe pertenecer a un rango privado RFC1918.")
    except ValueError:
        vpn_network = ipaddress.ip_network(LAB_VPN_NETWORK)
        blockers.append("Indica una red VPN IPv4 válida.")
    if config.internet_routing == "full_tunnel" and not config.dns_servers:
        blockers.append("La salida de Internet por VPN requiere al menos un DNS.")
    if any(ipaddress.ip_address(address).version != 4 for address in config.dns_servers):
        blockers.append("El servidor VPN solo admite servidores DNS IPv4.")
    for route_value in config.routes:
        try:
            route = ipaddress.ip_network(route_value, strict=False)
        except ValueError:
            blockers.append("Cada ruta debe ser una red IPv4 válida.")
            break
        if route.version != 4 or route.prefixlen == 0:
            blockers.append("Las rutas configuradas deben ser IPv4 y no pueden reemplazar la ruta predeterminada.")
            break
        if route.overlaps(vpn_network):
            blockers.append("Una ruta no puede solaparse con la red VPN configurada.")
            break
    return blockers


def open_database() -> sqlite3.Connection:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=5)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database() -> None:
    with closing(open_database()) as connection:
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS clients (
                    id TEXT PRIMARY KEY NOT NULL,
                    name TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (length(trim(name)) BETWEEN 1 AND 64),
                    state TEXT NOT NULL CHECK (state = 'registered'),
                    mode TEXT NOT NULL CHECK (mode = 'development'),
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS server_config (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    config_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS server_config_active (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    config_json TEXT NOT NULL,
                    applied_at TEXT NOT NULL,
                    applied_by TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS server_config_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL CHECK (event_type IN ('server_config.saved', 'server_config.activated')),
                    actor TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS client_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_id TEXT NOT NULL,
                    event_type TEXT NOT NULL CHECK (event_type = 'client.registered'),
                    actor TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )


            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS client_deletions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_id TEXT NOT NULL,
                    client_name TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS client_credentials (
                    client_id TEXT PRIMARY KEY NOT NULL,
                    common_name TEXT NOT NULL UNIQUE,
                    status TEXT NOT NULL CHECK (status IN ('active', 'revoked')),
                    issued_at TEXT NOT NULL,
                    revoked_at TEXT
                )
                """
            )

            credential_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(client_credentials)")
            }
            for column, definition in (
                ("validity_mode", "TEXT"),
                ("validity_days", "INTEGER"),
                ("expires_at", "TEXT"),
            ):
                if column not in credential_columns:
                    connection.execute(f"ALTER TABLE client_credentials ADD COLUMN {column} {definition}")

            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS client_credential_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_id TEXT NOT NULL,
                    client_name TEXT NOT NULL,
                    event_type TEXT NOT NULL CHECK (event_type IN ('client.profile_issued', 'client.profile_revoked')),
                    actor TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS client_login_auth (
                    client_id TEXT PRIMARY KEY NOT NULL,
                    username TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS client_login_auth_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_id TEXT NOT NULL,
                    client_name TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            draft_row = connection.execute(
                "SELECT config_json, updated_at FROM server_config WHERE id = 1"
            ).fetchone()
            active_row = connection.execute(
                "SELECT id FROM server_config_active WHERE id = 1"
            ).fetchone()
            if draft_row is not None and active_row is None:
                try:
                    legacy_config = ServerConfig.model_validate_json(draft_row["config_json"])
                except ValueError:
                    legacy_config = None
                if legacy_config is not None and not lab_configuration_blockers(legacy_config, saved=True):
                    connection.execute(
                        """
                        INSERT INTO server_config_active (id, config_json, applied_at, applied_by)
                        VALUES (1, ?, ?, 'migration')
                        """,
                        (draft_row["config_json"], draft_row["updated_at"]),
                    )
                    connection.execute(
                        """
                        INSERT INTO server_config_events (event_type, actor, created_at)
                        VALUES ('server_config.activated', 'migration', ?)
                        """,
                        (draft_row["updated_at"],),
                    )


def client_from_row(row: sqlite3.Row) -> ClientRecord:
    keys = row.keys()
    username = row["auth_username"] if "auth_username" in keys else None
    validity_mode = row["certificate_validity_mode"] if "certificate_validity_mode" in keys else None
    validity_days = row["certificate_validity_days"] if "certificate_validity_days" in keys else None
    expires_at = row["certificate_expires_at"] if "certificate_expires_at" in keys else None
    return ClientRecord(
        id=UUID(row["id"]),
        name=row["name"],
        state=row["state"],
        mode=row["mode"],
        created_at=datetime.fromisoformat(row["created_at"]),
        username_auth_enabled=username is not None,
        username=username,
        certificate_validity_mode=validity_mode,
        certificate_validity_days=validity_days,
        certificate_expires_at=datetime.fromisoformat(expires_at) if expires_at else None,
    )


def load_server_config_state(connection: sqlite3.Connection) -> ServerConfigState:
    draft = connection.execute(
        "SELECT config_json, updated_at FROM server_config WHERE id = 1"
    ).fetchone()
    active = connection.execute(
        "SELECT config_json, applied_at, applied_by FROM server_config_active WHERE id = 1"
    ).fetchone()
    if draft is None:
        return ServerConfigState(
            active_config=ServerConfig.model_validate_json(active["config_json"]) if active else None,
            applied_at=datetime.fromisoformat(active["applied_at"]) if active else None,
            applied_by=active["applied_by"] if active else None,
        )
    return ServerConfigState(
        config=ServerConfig.model_validate_json(draft["config_json"]),
        saved=True,
        updated_at=datetime.fromisoformat(draft["updated_at"]),
        active_config=ServerConfig.model_validate_json(active["config_json"]) if active else None,
        applied_at=datetime.fromisoformat(active["applied_at"]) if active else None,
        applied_by=active["applied_by"] if active else None,
    )


initialize_database()
initialize_auth_schema()
app.include_router(auth_router)


@app.get("/api/health", tags=["health"])
def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "openvpn-manager-api", "version": app.version}


@app.get(
    "/api/clients",
    response_model=list[ClientRecord],
    tags=["clients"],
    summary="Listar registros de clientes",
    description="Devuelve registros de clientes; no representa clientes conectados a una VPN.",
)
def list_clients(user: dict = Depends(current_user)) -> list[ClientRecord]:
    with closing(open_database()) as connection:
        rows = connection.execute(
            """
            SELECT c.id, c.name, c.state, c.mode, c.created_at,
                   a.username AS auth_username,
                   cc.validity_mode AS certificate_validity_mode,
                   cc.validity_days AS certificate_validity_days,
                   cc.expires_at AS certificate_expires_at
            FROM clients AS c
            LEFT JOIN client_login_auth AS a ON a.client_id = c.id
            LEFT JOIN client_credentials AS cc ON cc.client_id = c.id
            ORDER BY c.created_at DESC, c.id ASC
            """
        ).fetchall()
    return [client_from_row(row) for row in rows]


@app.get(
    "/api/overview/summary",
    tags=["overview"],
    summary="Resumen de perfiles disponibles",
    description="Devuelve el total de perfiles emitidos que siguen activos y disponibles.",
)
def overview_summary(_user: dict = Depends(current_user)) -> dict[str, int]:
    with closing(open_database()) as connection:
        rows = connection.execute(
            """
            SELECT DISTINCT c.id
            FROM clients AS c
            JOIN client_credentials AS credential ON credential.client_id = c.id
            WHERE c.mode = 'development'
              AND c.state = 'registered'
              AND credential.status = 'active'
            """
        ).fetchall()

    available_profiles = sum(
        1 for row in rows if profile_exists(UUID(str(row["id"])))
    )
    return {"profiles": available_profiles}


@app.post(
    "/api/clients",
    response_model=ClientRecord,
    status_code=status.HTTP_201_CREATED,
    tags=["clients"],
    summary="Crear un cliente VPN",
    description="Emite el certificado individual y conserva el perfil .ovpn protegido.",
)
def create_client(payload: ClientCreate, user: dict = Depends(require_roles("admin", "operator")), _: None = Depends(require_csrf)) -> ClientRecord:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="El nombre no puede estar vacío.")

    if payload.use_password_auth:
        auth_username = (payload.username or "").strip()
        auth_password = payload.password.get_secret_value() if payload.password else ""
        if (
            not auth_username
            or len(auth_username) > 64
            or any(ord(char) < 32 or ord(char) == 127 for char in auth_username)
        ):
            raise HTTPException(status_code=422, detail="Indica un usuario válido de hasta 64 caracteres.")
        if (
            not 12 <= len(auth_password) <= 128
            or any(ord(char) < 32 or ord(char) == 127 for char in auth_password)
        ):
            raise HTTPException(
                status_code=422,
                detail="La contraseña debe tener entre 12 y 128 caracteres y no incluir saltos de línea.",
            )
    else:
        auth_username = None
        auth_password = None
        if payload.username is not None or payload.password is not None:
            raise HTTPException(status_code=422, detail="Activa la autenticación para usar usuario y contraseña.")

    with closing(open_database()) as connection:
        config_row = connection.execute(
            "SELECT config_json FROM server_config_active WHERE id = 1"
        ).fetchone()
        duplicate = connection.execute(
            "SELECT 1 FROM clients WHERE name = ?", (name,)
        ).fetchone()
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="Ya existe un registro con ese nombre.")
    if config_row is None:
        raise HTTPException(status_code=409, detail="Guarda y activa primero una configuración compatible para perfiles nuevos.")

    config = ServerConfig.model_validate_json(config_row["config_json"])
    blockers = lab_configuration_blockers(config, saved=True)
    if blockers:
        raise HTTPException(status_code=409, detail="No se puede emitir el perfil: " + " ".join(blockers))
    if config.authentication == "certificate_and_password" and not payload.use_password_auth:
        raise HTTPException(
            status_code=422,
            detail="La configuración del servidor exige usuario y contraseña. Activa esta opción y completa ambos campos.",
        )

    client = ClientRecord(
        id=uuid4(),
        name=name,
        created_at=datetime.now(timezone.utc),
        username_auth_enabled=auth_username is not None,
        username=auth_username,
    )
    actor = str(user.get("username") or user.get("id") or "admin")
    try:
        issue_result = issue_lab_client(
            client.id,
            config.public_host,
            dns_servers=config.dns_servers,
            routes=config.routes,
            internet_routing=config.internet_routing,
            auth_username=auth_username,
            auth_password=auth_password,
            tls_min_version=config.tls_min_version,
            data_ciphers=config.data_ciphers,
            connect_timeout=config.connect_timeout,
            connect_retry_interval=config.connect_retry_interval,
            connect_retry_max=config.connect_retry_max,
            certificate_validity_mode=payload.certificate_validity_mode,
            certificate_validity_days=payload.certificate_validity_days,
        )
    except LabControlUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except LabControlError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error

    expires_at_value = issue_result.get("certificate_expires_at")
    if not isinstance(expires_at_value, str):
        raise HTTPException(status_code=502, detail="El servicio OpenVPN no devolvió la fecha de caducidad del certificado.")
    try:
        expires_at = datetime.fromisoformat(expires_at_value)
    except ValueError as error:
        raise HTTPException(status_code=502, detail="El servicio OpenVPN devolvió una fecha de caducidad no válida.") from error
    client = client.model_copy(update={
        "certificate_validity_mode": payload.certificate_validity_mode,
        "certificate_validity_days": payload.certificate_validity_days if payload.certificate_validity_mode == "days" else None,
        "certificate_expires_at": expires_at,
    })

    common_name = common_name_for(client.id)
    try:
        with closing(open_database()) as connection:
            with connection:
                connection.execute(
                    "INSERT INTO clients (id, name, state, mode, created_at) VALUES (?, ?, ?, ?, ?)",
                    (str(client.id), client.name, client.state, client.mode, client.created_at.isoformat()),
                )
                connection.execute(
                    "INSERT INTO client_events (client_id, event_type, actor, created_at) VALUES (?, ?, ?, ?)",
                    (str(client.id), "client.registered", actor, client.created_at.isoformat()),
                )
                connection.execute(
                    "INSERT INTO client_credentials (client_id, common_name, status, issued_at, validity_mode, validity_days, expires_at) VALUES (?, ?, 'active', ?, ?, ?, ?)",
                    (
                        str(client.id),
                        common_name,
                        client.created_at.isoformat(),
                        client.certificate_validity_mode,
                        client.certificate_validity_days,
                        client.certificate_expires_at.isoformat() if client.certificate_expires_at else None,
                    ),
                )
                connection.execute(
                    "INSERT INTO client_credential_events (client_id, client_name, event_type, actor, created_at) VALUES (?, ?, 'client.profile_issued', ?, ?)",
                    (str(client.id), client.name, actor, client.created_at.isoformat()),
                )
                if auth_username is not None:
                    connection.execute(
                        "INSERT INTO client_login_auth (client_id, username, created_at) VALUES (?, ?, ?)",
                        (str(client.id), auth_username, client.created_at.isoformat()),
                    )
    except sqlite3.IntegrityError as error:
        try:
            revoke_lab_client(client.id)
        except LabControlError as revoke_error:
            raise HTTPException(
                status_code=502,
                detail="Se emitió un perfil pero no se pudo completar el registro; requiere revisión manual.",
            ) from revoke_error
        raise HTTPException(status_code=409, detail="Ya existe un registro con ese nombre.") from error
    return client

@app.get(
    "/api/clients/{client_id}",
    response_model=ClientRecord,
    tags=["clients"],
    summary="Consultar un cliente VPN",
    description="Devuelve el registro local. No accede a certificados ni al servicio OpenVPN.",
)
def get_client(client_id: UUID, user: dict = Depends(current_user)) -> ClientRecord:
    with closing(open_database()) as connection:
        row = connection.execute(
            """
            SELECT c.id, c.name, c.state, c.mode, c.created_at,
                   a.username AS auth_username,
                   cc.validity_mode AS certificate_validity_mode,
                   cc.validity_days AS certificate_validity_days,
                   cc.expires_at AS certificate_expires_at
            FROM clients AS c
            LEFT JOIN client_login_auth AS a ON a.client_id = c.id
            LEFT JOIN client_credentials AS cc ON cc.client_id = c.id
            WHERE c.id = ?
            """,
            (str(client_id),),
        ).fetchone()

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="No existe un cliente con ese identificador.",
        )

    return client_from_row(row)

@app.put(
    "/api/clients/{client_id}/credentials",
    response_model=ClientCredentialsUpdateResult,
    tags=["clients"],
    summary="Actualizar credenciales VPN de un cliente",
)
def update_client_credentials(
    client_id: UUID,
    payload: ClientCredentialsUpdate,
    user: dict = Depends(require_roles("admin", "operator")),
    _: None = Depends(require_csrf),
) -> ClientCredentialsUpdateResult:
    with closing(open_database()) as connection:
        row = connection.execute(
            """
            SELECT c.id, c.name, c.mode, cc.status
            FROM clients AS c
            LEFT JOIN client_credentials AS cc ON cc.client_id = c.id
            WHERE c.id = ?
            """,
            (str(client_id),),
        ).fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="No existe ese cliente.")
    if row["mode"] != "development":
        raise HTTPException(
            status_code=409,
            detail="Solo se pueden actualizar credenciales en clientes VPN.",
        )
    if row["status"] != "active":
        raise HTTPException(
            status_code=409,
            detail="El certificado del cliente está revocado; no se pueden actualizar sus credenciales.",
        )

    try:
        control_result = update_lab_client_auth(
            client_id,
            payload.username,
            payload.password.get_secret_value(),
        )
    except LabControlUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except LabControlError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error

    session_terminated = control_result.get("session_terminated")
    if session_terminated not in (True, False, None):
        session_terminated = None

    now = datetime.now(timezone.utc).isoformat()
    actor = str(user.get("username") or user.get("id") or "admin")
    with closing(open_database()) as connection:
        with connection:
            connection.execute(
                """
                INSERT INTO client_login_auth (client_id, username, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(client_id) DO UPDATE SET
                    username = excluded.username,
                    created_at = excluded.created_at
                """,
                (str(client_id), payload.username, now),
            )
            connection.execute(
                """
                INSERT INTO client_login_auth_events
                    (client_id, client_name, actor, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (str(client_id), row["name"], actor, now),
            )
            updated_row = connection.execute(
                """
                SELECT c.id, c.name, c.state, c.mode, c.created_at,
                       a.username AS auth_username,
                   cc.validity_mode AS certificate_validity_mode,
                   cc.validity_days AS certificate_validity_days,
                   cc.expires_at AS certificate_expires_at
                FROM clients AS c
                LEFT JOIN client_login_auth AS a ON a.client_id = c.id
            LEFT JOIN client_credentials AS cc ON cc.client_id = c.id
                WHERE c.id = ?
                """,
                (str(client_id),),
            ).fetchone()

    return ClientCredentialsUpdateResult(
        client=client_from_row(updated_row),
        session_terminated=session_terminated,
    )


@app.delete(
    "/api/clients/{client_id}",
    response_model=ClientEventRecord,
    tags=["clients"],
    summary="Revocar y eliminar un cliente VPN",
    description="Revoca el certificado del cliente, retira su perfil descargable y conserva la auditoría.",
)
def delete_client(client_id: UUID, user: dict = Depends(require_roles("admin", "operator")), _: None = Depends(require_csrf)) -> ClientEventRecord:
    with closing(open_database()) as connection:
        row = connection.execute(
            "SELECT id, name, mode FROM clients WHERE id = ?", (str(client_id),)
        ).fetchone()
        credential = connection.execute(
            "SELECT status FROM client_credentials WHERE client_id = ?", (str(client_id),)
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="No existe un cliente con ese identificador.")
    if row["mode"] != "development":
        raise HTTPException(status_code=409, detail="Solo se pueden eliminar clientes VPN.")

    actor = str(user.get("username") or user.get("id") or "admin")
    if credential is not None and credential["status"] == "active":
        try:
            revoke_lab_client(client_id)
        except LabControlUnavailable as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        except LabControlError as error:
            raise HTTPException(status_code=502, detail=str(error)) from error

    deleted_at = datetime.now(timezone.utc)
    with closing(open_database()) as connection:
        with connection:
            current = connection.execute(
                "SELECT id, name, mode FROM clients WHERE id = ?", (str(client_id),)
            ).fetchone()
            if current is None:
                raise HTTPException(status_code=404, detail="El cliente ya no existe.")
            if current["mode"] != "development":
                raise HTTPException(status_code=409, detail="Solo se pueden eliminar clientes VPN.")

            current_credential = connection.execute(
                "SELECT status FROM client_credentials WHERE client_id = ?", (str(client_id),)
            ).fetchone()
            if current_credential is not None and current_credential["status"] == "active":
                connection.execute(
                    "UPDATE client_credentials SET status = 'revoked', revoked_at = ? WHERE client_id = ? AND status = 'active'",
                    (deleted_at.isoformat(), str(client_id)),
                )
                connection.execute(
                    "INSERT INTO client_credential_events (client_id, client_name, event_type, actor, created_at) VALUES (?, ?, 'client.profile_revoked', ?, ?)",
                    (str(client_id), current["name"], actor, deleted_at.isoformat()),
                )

            connection.execute(
                "INSERT INTO client_deletions (client_id, client_name, actor, created_at) VALUES (?, ?, ?, ?)",
                (str(client_id), current["name"], actor, deleted_at.isoformat()),
            )
            connection.execute(
                "DELETE FROM client_login_auth WHERE client_id = ?", (str(client_id),)
            )
            deleted = connection.execute(
                "DELETE FROM clients WHERE id = ? AND mode = 'development'", (str(client_id),)
            )
            if deleted.rowcount != 1:
                raise HTTPException(status_code=409, detail="El cliente cambió y no se pudo eliminar.")

    return ClientEventRecord(
        id=f"client.deleted:{client_id}",
        client_id=client_id,
        event_type="client.deleted",
        actor=actor,
        created_at=deleted_at,
        client_name=row["name"],
    )

@app.get(
    "/api/client-deletions",
    response_model=list[ClientEventRecord],
    tags=["clients"],
    summary="Consultar las bajas y revocaciones recientes de clientes VPN",
    description="Devuelve las bajas y revocaciones conservadas en la auditoría local.",
)
def list_client_deletions(user: dict = Depends(current_user)) -> list[ClientEventRecord]:
    with closing(open_database()) as connection:
        rows = connection.execute(
            """
            SELECT id, client_id, actor, created_at, client_name, event_type
            FROM (
                SELECT id, client_id, actor, created_at, client_name, 'client.deleted' AS event_type
                FROM client_deletions
                UNION ALL
                SELECT id, client_id, actor, created_at, client_name, event_type
                FROM client_credential_events
                WHERE event_type = 'client.profile_revoked'
            )
            ORDER BY created_at DESC, id DESC
            LIMIT 50
            """
        ).fetchall()

    return [
        ClientEventRecord(
            id=f"{row['event_type']}:{row['id']}",
            client_id=UUID(row["client_id"]),
            event_type=row["event_type"],
            actor=row["actor"],
            created_at=datetime.fromisoformat(row["created_at"]),
            client_name=row["client_name"],
        )
        for row in rows
    ]


@app.get(
    "/api/clients/{client_id}/profile-preview",
    response_model=ClientProfilePreview,
    tags=["clients"],
    summary="Consultar la vista previa del perfil de conexión",
    description="Indica si el servidor VPN puede entregar el perfil .ovpn y qué opciones del borrador aún no aplica.",
)
def get_client_profile_preview(
    client_id: UUID, user: dict = Depends(current_user)
) -> ClientProfilePreview:
    with closing(open_database()) as connection:
        client = connection.execute(
            "SELECT id, name, mode FROM clients WHERE id = ?", (str(client_id),)
        ).fetchone()
        credential = connection.execute(
            "SELECT status FROM client_credentials WHERE client_id = ?", (str(client_id),)
        ).fetchone()
        login_auth = connection.execute(
            "SELECT username FROM client_login_auth WHERE client_id = ?", (str(client_id),)
        ).fetchone()
        draft_row = connection.execute(
            "SELECT id FROM server_config WHERE id = 1"
        ).fetchone()
        config_row = connection.execute(
            "SELECT config_json FROM server_config_active WHERE id = 1"
        ).fetchone()

    if client is None:
        raise HTTPException(status_code=404, detail="No existe un cliente con ese identificador.")
    if client["mode"] != "development":
        raise HTTPException(status_code=409, detail="La vista previa solo está disponible para clientes VPN.")

    saved = config_row is not None
    config = ServerConfig.model_validate_json(config_row["config_json"]) if saved else ServerConfig()
    blockers = lab_configuration_blockers(config, saved=saved)
    certificate_status = credential["status"] if credential is not None else "not_issued"
    has_profile = profile_exists(client_id) if certificate_status == "active" else False
    if certificate_status == "not_issued":
        blockers.append("Aún no se ha emitido un certificado para este cliente.")
    elif certificate_status == "revoked":
        blockers.append("El certificado de este cliente está revocado.")
    elif not has_profile:
        blockers.append("No se encuentra el archivo de perfil emitido.")

    return ClientProfilePreview(
        client_id=UUID(client["id"]),
        client_name=client["name"],
        server_config_saved=draft_row is not None,
        server_config_active=saved,
        server_name=config.server_name,
        public_host=config.public_host,
        port=config.port,
        protocol=config.protocol,
        vpn_network=config.vpn_network or LAB_VPN_NETWORK,
        dns_servers=config.dns_servers,
        routes=config.routes,
        authentication=(
            "certificate_and_password" if login_auth is not None else "certificate_only"
        ),
        certificate_status=certificate_status,
        profile_available=has_profile and not lab_configuration_blockers(config, saved=saved),
        blockers=blockers,
    )


def profile_download_filename(client_name: str) -> str:
    """Use the client's display name while keeping a portable .ovpn filename."""
    safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", client_name).strip(" .")
    if not safe_name:
        safe_name = "cliente"
    reserved_names = {"CON", "PRN", "AUX", "NUL"}
    reserved_names.update(f"COM{number}" for number in range(1, 10))
    reserved_names.update(f"LPT{number}" for number in range(1, 10))
    if safe_name.split(".", 1)[0].upper() in reserved_names:
        safe_name = f"_{safe_name}"
    return f"{safe_name}.ovpn"


@app.get(
    "/api/clients/{client_id}/profile",
    tags=["clients"],
    summary="Descargar el perfil .ovpn del cliente",
)
def download_client_profile(
    client_id: UUID, user: dict = Depends(require_roles("admin", "operator"))
) -> FileResponse:
    with closing(open_database()) as connection:
        client = connection.execute(
            "SELECT name, mode FROM clients WHERE id = ?", (str(client_id),)
        ).fetchone()
        credential = connection.execute(
            "SELECT status FROM client_credentials WHERE client_id = ?", (str(client_id),)
        ).fetchone()
        config_row = connection.execute(
            "SELECT config_json FROM server_config_active WHERE id = 1"
        ).fetchone()

    if client is None or client["mode"] != "development":
        raise HTTPException(status_code=404, detail="No existe un cliente disponible para descargar.")
    if credential is None or credential["status"] != "active":
        raise HTTPException(status_code=409, detail="Este cliente no tiene un certificado activo.")
    config = ServerConfig.model_validate_json(config_row["config_json"]) if config_row else ServerConfig()
    blockers = lab_configuration_blockers(config, saved=config_row is not None)
    if blockers:
        raise HTTPException(status_code=409, detail="El perfil no está disponible: " + " ".join(blockers))
    profile_path = profile_path_for(client_id)
    if not profile_exists(client_id):
        raise HTTPException(status_code=404, detail="No se encuentra el perfil .ovpn de este cliente.")
    try:
        refresh_lab_client_profile(
            client_id,
            config.public_host,
            tls_min_version=config.tls_min_version,
            data_ciphers=config.data_ciphers,
            connect_timeout=config.connect_timeout,
            connect_retry_interval=config.connect_retry_interval,
            connect_retry_max=config.connect_retry_max,
        )
    except LabControlUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except LabControlError as error:
        raise HTTPException(
            status_code=502,
            detail="No se pudo actualizar el perfil con la configuración activa: " + str(error),
        ) from error
    return FileResponse(
        path=profile_path,
        media_type="application/x-openvpn-profile",
        filename=profile_download_filename(client["name"]),
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )

@app.get(
    "/api/clients/{client_id}/events",
    response_model=list[ClientEventRecord],
    tags=["clients"],
    summary="Consultar la actividad de un cliente VPN",
    description="Devuelve eventos locales de auditoría, incluso si el cliente ya fue eliminado.",
)
def list_client_events(client_id: UUID, user: dict = Depends(current_user)) -> list[ClientEventRecord]:
    with closing(open_database()) as connection:
        client = connection.execute(
            "SELECT id FROM clients WHERE id = ?",
            (str(client_id),),
        ).fetchone()
        rows = connection.execute(
            """
            SELECT id, client_id, event_type, actor, created_at,
                   NULL AS client_name
            FROM client_events
            WHERE client_id = ?
            UNION ALL
            SELECT id, client_id, 'client.deleted' AS event_type, actor,
                   created_at, client_name
            FROM client_deletions
            WHERE client_id = ?
            UNION ALL
            SELECT id, client_id, event_type, actor, created_at, client_name
            FROM client_credential_events
            WHERE client_id = ?
            UNION ALL
            SELECT id, client_id, 'client.credentials_updated' AS event_type,
                   actor, created_at, client_name
            FROM client_login_auth_events
            WHERE client_id = ?
            ORDER BY created_at DESC, event_type DESC
            LIMIT 50
            """,
            (str(client_id), str(client_id), str(client_id), str(client_id)),
        ).fetchall()

    if client is None and not rows:
        raise HTTPException(
            status_code=404,
            detail="No existe actividad para ese identificador",
        )

    return [
        ClientEventRecord(
            id=f"{row['event_type']}:{row['id']}",
            client_id=UUID(row["client_id"]),
            event_type=row["event_type"],
            actor=row["actor"],
            created_at=datetime.fromisoformat(row["created_at"]),
            client_name=row["client_name"],
        )
        for row in rows
    ]



class AuditEventRecord(BaseModel):
    id: str
    category: Literal["clients", "server", "users"]
    event_type: str
    label: str
    actor: str
    target: str | None = None
    created_at: datetime


class AuditEventPage(BaseModel):
    items: list[AuditEventRecord]
    total: int
    offset: int
    limit: int


@app.get(
    "/api/audit-events",
    response_model=AuditEventPage,
    tags=["audit"],
    summary="Consultar actividad administrativa unificada",
    description="Incluye cambios de clientes, configuración y cuentas. No devuelve secretos ni detalles internos de credenciales.",
)
def list_audit_events(
    category: str = "all",
    search: str = "",
    event_type: str = "",
    actor: str = "",
    offset: int = 0,
    limit: int = 25,
    _: dict = Depends(require_roles("admin")),
) -> AuditEventPage:
    allowed_categories = {"all", "clients", "server", "users"}
    if category not in allowed_categories:
        raise HTTPException(status_code=422, detail="El filtro de área no es válido.")

    safe_limit = max(1, min(limit, 100))
    safe_offset = max(0, offset)
    normalized_search = search.strip()[:100].lower()
    pattern = f"%{normalized_search}%"
    normalized_event_type = event_type.strip().lower()[:80]
    normalized_actor = actor.strip().lower()[:100]
    actor_pattern = f"%{normalized_actor}%"
    events_query = """
        SELECT 'client:' || e.id AS id, 'clients' AS category, e.event_type,
               CASE e.event_type
                   WHEN 'client.registered' THEN 'Cliente registrado'
                   WHEN 'client.deleted' THEN 'Cliente eliminado'
                   WHEN 'client.profile_issued' THEN 'Certificado y perfil emitidos'
                   WHEN 'client.profile_revoked' THEN 'Certificado revocado'
                   WHEN 'client.credentials_updated' THEN 'Credenciales VPN actualizadas'
                   ELSE 'Actividad de cliente'
               END AS label,
               e.actor,
               COALESCE(
                   c.name,
                   (SELECT d.client_name FROM client_deletions d
                    WHERE d.client_id = e.client_id ORDER BY d.id DESC LIMIT 1),
                   (SELECT ce.client_name FROM client_credential_events ce
                    WHERE ce.client_id = e.client_id ORDER BY ce.id DESC LIMIT 1)
               ) AS target,
               e.created_at
        FROM client_events e LEFT JOIN clients c ON c.id = e.client_id
        UNION ALL
        SELECT 'deleted:' || id, 'clients', 'client.deleted', 'Cliente eliminado',
               actor, client_name, created_at FROM client_deletions
        UNION ALL
        SELECT 'credential:' || id, 'clients', event_type,
               CASE event_type
                   WHEN 'client.profile_issued' THEN 'Certificado y perfil emitidos'
                   WHEN 'client.profile_revoked' THEN 'Certificado revocado'
                   ELSE 'Actividad de certificado'
               END,
               actor, client_name, created_at FROM client_credential_events
        UNION ALL
        SELECT 'client-auth:' || id, 'clients', 'client.credentials_updated',
               'Credenciales VPN actualizadas', actor, client_name, created_at
        FROM client_login_auth_events
        UNION ALL
        SELECT 'server:' || id, 'server', event_type,
               CASE event_type
                   WHEN 'server_config.saved' THEN 'Borrador de servidor guardado'
                   WHEN 'server_config.activated' THEN 'Política para perfiles nuevos activada'
                   ELSE 'Configuración del servidor actualizada'
               END,
               actor, 'Servidor individual', created_at FROM server_config_events
        UNION ALL
        SELECT 'user:' || id, 'users', event_type,
               CASE event_type
                   WHEN 'user.bootstrap' THEN 'Administrador inicial configurado'
                   WHEN 'user.created' THEN 'Usuario del portal creado'
                   WHEN 'user.updated' THEN 'Cuenta, permisos o contraseña actualizados'
                   WHEN 'login.succeeded' THEN 'Inicio de sesión correcto'
                   WHEN 'logout' THEN 'Sesión cerrada'
                   ELSE 'Actividad de usuario'
               END,
               COALESCE(actor_username, 'Sistema'), target_username, created_at
        FROM admin_audit_events
    """
    filtered_query = f"""
        SELECT * FROM ({events_query}) AS audit
        WHERE (? = 'all' OR category = ?)
          AND (? = '' OR LOWER(label || ' ' || event_type || ' ' || actor || ' ' || COALESCE(target, '')) LIKE ?)
        AND (? = '' OR LOWER(event_type) = ?)
        AND (? = '' OR LOWER(COALESCE(actor, '')) LIKE ?)
    """
    filter_params = (
        category, category, normalized_search, pattern,
        normalized_event_type, normalized_event_type, normalized_actor, actor_pattern,
    )
    with closing(open_database()) as connection:
        total_row = connection.execute(
            f"SELECT COUNT(*) FROM ({filtered_query})",
            filter_params,
        ).fetchone()
        rows = connection.execute(
            f"{filtered_query} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            (*filter_params, safe_limit, safe_offset),
        ).fetchall()

    return AuditEventPage(
        items=[
            AuditEventRecord(
                id=row["id"],
                category=row["category"],
                event_type=row["event_type"],
                label=row["label"],
                actor=row["actor"],
                target=row["target"],
                created_at=datetime.fromisoformat(row["created_at"]),
            )
            for row in rows
        ],
        total=int(total_row[0]),
        offset=safe_offset,
        limit=safe_limit,
    )


PORTAL_TLS_CERTIFICATE = Path(os.getenv("OPENVPN_MANAGER_TLS_CERTIFICATE", "/etc/ssl/certs/openvpn-manager-dev.crt"))
PORTAL_TLS_HELPER = "/usr/local/sbin/openvpn-manager-ssl-apply"


def read_portal_tls_certificate() -> dict:
    try:
        result = subprocess.run(
            ["/usr/bin/openssl", "x509", "-in", str(PORTAL_TLS_CERTIFICATE), "-noout", "-subject", "-issuer", "-startdate", "-enddate", "-fingerprint", "-sha256", "-nameopt", "RFC2253"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise HTTPException(status_code=503, detail="No se pudo consultar el certificado SSL activo.") from error
    if result.returncode != 0:
        raise HTTPException(status_code=503, detail="No se pudo consultar el certificado SSL activo.")
    values = {}
    for line in result.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key.strip().lower()] = value.strip()
    try:
        start = datetime.strptime(values["notbefore"], "%b %d %H:%M:%S %Y GMT").replace(tzinfo=timezone.utc)
        end = datetime.strptime(values["notafter"], "%b %d %H:%M:%S %Y GMT").replace(tzinfo=timezone.utc)
    except (KeyError, ValueError) as error:
        raise HTTPException(status_code=503, detail="El certificado activo no contiene fechas válidas.") from error
    fingerprint = values.get("sha256 fingerprint", values.get("sha256", "")).replace(":", "").upper()
    return {
        "subject": values.get("subject", ""),
        "issuer": values.get("issuer", ""),
        "not_before": start.isoformat(),
        "not_after": end.isoformat(),
        "fingerprint_sha256": fingerprint,
    }


@app.get("/api/settings/ssl", tags=["portal_settings"])
def get_portal_tls_status(user: dict = Depends(require_roles("admin"))) -> dict:
    return {"https_enabled": True, "https_port": int(os.getenv("OPENVPN_MANAGER_HTTPS_PORT", "443")), "certificate": read_portal_tls_certificate()}


@app.post("/api/settings/ssl", tags=["portal_settings"])
def update_portal_tls(payload: PortalTlsUpdate, request: Request, user: dict = Depends(require_roles("admin")), _: None = Depends(require_csrf)) -> dict:
    if request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip().lower() != "https":
        raise HTTPException(status_code=400, detail="Los certificados solo se pueden enviar mediante HTTPS.")
    helper_input = json.dumps({
        "certificate_pem": payload.certificate_pem,
        "private_key_pem": payload.private_key_pem.get_secret_value(),
        "dry_run": False,
    })
    try:
        command = [PORTAL_TLS_HELPER]
        if os.geteuid() != 0:
            command = ["/usr/bin/sudo", "-n", PORTAL_TLS_HELPER]
        result = subprocess.run(
            command,
            input=helper_input,
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
            env={
                "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
                "LANG": "C.UTF-8",
                **{
                    key: os.environ[key]
                    for key in (
                        "OPENVPN_MANAGER_DOCKER_MODE",
                        "OPENVPN_MANAGER_TLS_CERTIFICATE",
                        "OPENVPN_MANAGER_TLS_KEY",
                        "OPENVPN_MANAGER_NGINX_CONFIG",
                        "OPENVPN_MANAGER_SSL_BACKUP_ROOT",
                        "OPENVPN_MANAGER_SSL_LOCK_PATH",
                        "OPENVPN_MANAGER_INTERNAL_HTTPS_PORT",
                    )
                    if key in os.environ
                },
            },
        )
    except subprocess.TimeoutExpired as error:
        raise HTTPException(status_code=504, detail="La aplicación del certificado superó el tiempo límite.") from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="No se pudo ejecutar el aplicador seguro de certificados.") from error
    try:
        helper_result = json.loads(result.stdout)
    except (json.JSONDecodeError, TypeError):
        helper_result = {}
    if result.returncode != 0 or not helper_result.get("ok"):
        error_code = helper_result.get("error_code")
        status_code = 422 if error_code == "invalid_certificate" else 503
        message = helper_result.get("error") or "No se pudo aplicar el certificado. El certificado activo se conserva si la validación falla."
        raise HTTPException(status_code=status_code, detail=message)
    certificate = helper_result["certificate"]
    with closing(open_database()) as connection:
        record_audit(
            connection,
            str(user.get("username") or "admin"),
            "portal.ssl_certificate_updated",
            "panel HTTPS",
            {
                "subject": certificate.get("subject"),
                "not_after": certificate.get("not_after"),
                "fingerprint_sha256": certificate.get("fingerprint_sha256"),
                "backup_id": helper_result.get("backup_id"),
            },
        )
        connection.commit()
    return {"ok": True, "https_port": int(os.getenv("OPENVPN_MANAGER_HTTPS_PORT", "443")), "certificate": certificate, "backup_id": helper_result.get("backup_id")}


def read_lab_container_status() -> tuple[bool, list[dict[str, object]]]:
    if os.getenv("OPENVPN_MANAGER_DOCKER_MODE", "").strip().lower() in {"1", "true", "yes"}:
        try:
            runtime = get_lab_runtime_status()
        except LabControlError:
            runtime = {}
        running = runtime.get("available") is True
        port = runtime.get("listener_port")
        protocol = runtime.get("listener_protocol")
        ports = [f"0.0.0.0:{port}→{port}/{protocol}"] if isinstance(port, int) and protocol in {"udp", "tcp"} else []
        image = os.getenv("OPENVPN_MANAGER_OPENVPN_IMAGE", "openvpn-manager-openvpn")
        state = "running" if running else "unavailable"
        health = "healthy" if running else "unavailable"
        return True, [
            {"name": "openvpn-manager-openvpn", "service": "openvpn-lab", "image": image,
             "state": state, "health": health, "started_at": None, "ports": ports},
            {"name": "openvpn-manager-control", "service": "openvpn-lab-control", "image": image,
             "state": state, "health": health, "started_at": None, "ports": []},
        ]
    try:
        result = subprocess.run(
            ["/usr/bin/sudo", "-n", "/usr/local/sbin/openvpn-manager-container-status"],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        payload = json.loads(result.stdout) if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return False, []
    if not isinstance(payload, dict) or payload.get("available") is not True:
        return False, []
    containers = payload.get("containers")
    if not isinstance(containers, list) or any(not isinstance(item, dict) for item in containers):
        return False, []
    return True, containers


@app.get(
    "/api/server/runtime",
    response_model=ServerRuntimeStatus,
    tags=["server configuration"],
    summary="Consultar el estado real del servidor OpenVPN",
)
def get_server_runtime(user: dict = Depends(current_user)) -> ServerRuntimeStatus:
    checked_at = datetime.now(timezone.utc)
    docker_available, containers = read_lab_container_status()
    try:
        runtime = get_lab_runtime_status()
    except LabControlError:
        return ServerRuntimeStatus(
            available=False,
            docker_available=docker_available,
            containers=containers,
            checked_at=checked_at,
            listener_reconfiguration_ready=lab_reconfiguration_ready(),
            message="No se pudo consultar el servicio OpenVPN.",
            container_status_source="control_socket" if os.getenv("OPENVPN_MANAGER_DOCKER_MODE", "").strip().lower() in {"1", "true", "yes"} else "docker",
        )
    connected_clients = runtime.get("connected_clients", [])
    if connected_clients:
        with closing(open_database()) as connection:
            rows = connection.execute(
                "SELECT id, name FROM clients"
            ).fetchall()
        friendly_names = {
            "om-" + str(row["id"]).replace("-", "").lower(): row["name"]
            for row in rows
        }
        runtime["connected_clients"] = [
            {
                **client,
                "profile_name": friendly_names.get(
                    str(client.get("profile_name") or ""),
                    str(client.get("profile_name") or "Cliente"),
                ),
            }
            for client in connected_clients
        ]

    return ServerRuntimeStatus(
        **runtime,
        docker_available=docker_available,
        containers=containers,
        checked_at=checked_at,
        listener_reconfiguration_ready=lab_reconfiguration_ready(),
        container_status_source="control_socket" if os.getenv("OPENVPN_MANAGER_DOCKER_MODE", "").strip().lower() in {"1", "true", "yes"} else "docker",
    )


@app.get(
    "/api/server/config",
    response_model=ServerConfigState,
    tags=["server configuration"],
    summary="Consultar el borrador y la política activa para perfiles nuevos",
)
def get_server_config(user: dict = Depends(current_user)) -> ServerConfigState:
    with closing(open_database()) as connection:
        return load_server_config_state(connection)


@app.put(
    "/api/server/config",
    response_model=ServerConfigState,
    tags=["server configuration"],
    summary="Guardar el borrador de configuración del servidor",
    description="Valida y guarda opciones localmente; no las activa para nuevos perfiles.",
)
def save_server_config(payload: ServerConfig, user: dict = Depends(require_roles("admin")), _: None = Depends(require_csrf)) -> ServerConfigState:
    updated_at = datetime.now(timezone.utc)
    actor = str(user.get("username") or user.get("id") or "admin")
    with closing(open_database()) as connection:
        with connection:
            connection.execute(
                """
                INSERT INTO server_config (id, config_json, updated_at)
                VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at
                """,
                (payload.model_dump_json(), updated_at.isoformat()),
            )
            connection.execute(
                "INSERT INTO server_config_events (event_type, actor, created_at) VALUES ('server_config.saved', ?, ?)",
                (actor, updated_at.isoformat()),
            )
        return load_server_config_state(connection)


@app.post(
    "/api/server/config/apply",
    response_model=ServerConfigState,
    tags=["server configuration"],
    summary="Activar la política guardada para perfiles nuevos",
    description="Comprueba el estado del servidor y activa DNS, rutas, salida y autenticación para nuevos perfiles. No reinicia OpenVPN.",
)
def apply_server_config(payload: ApplyServerConfigRequest = ApplyServerConfigRequest(), user: dict = Depends(require_roles("admin")), _: None = Depends(require_csrf)) -> ServerConfigState:
    with closing(open_database()) as connection:
        draft_row = connection.execute(
            "SELECT config_json FROM server_config WHERE id = 1"
        ).fetchone()
    if draft_row is None:
        raise HTTPException(status_code=409, detail="Guarda primero la configuración del servidor.")

    config = ServerConfig.model_validate_json(draft_row["config_json"])
    blockers = lab_configuration_blockers(config, saved=True)
    if blockers:
        raise HTTPException(status_code=409, detail="No se puede activar: " + " ".join(blockers))

    try:
        runtime = get_lab_runtime_status()
    except LabControlError as error:
        raise HTTPException(status_code=503, detail="El servicio OpenVPN no está disponible.") from error
    if (
        runtime.get("available") is not True
        or runtime.get("listener_protocol") not in {"udp", "tcp"}
        or not isinstance(runtime.get("listener_port"), int)
        or not 1 <= runtime["listener_port"] <= 65535
        or not isinstance(runtime.get("vpn_network"), str)
    ):
        raise HTTPException(status_code=409, detail="OpenVPN no informa un listener y una red válidos.")

    active_clients = runtime.get("active_clients", 0)
    if isinstance(active_clients, int) and active_clients > 0 and not payload.confirm_disconnect:
        raise HTTPException(status_code=409, detail=f"Hay {active_clients} cliente(s) conectado(s). Confirma la recarga para aplicar la política.")
    previous_listener = {
        "port": runtime["listener_port"],
        "protocol": runtime["listener_protocol"],
        "vpn_network": runtime["vpn_network"],
    }
    target_listener = {
        "port": config.port,
        "protocol": config.protocol,
        "vpn_network": config.vpn_network,
    }
    listener_changed = target_listener != previous_listener
    if listener_changed:
        if not lab_reconfiguration_ready():
            raise HTTPException(
                status_code=503,
                detail="Falta instalar el puente de control para aplicar puerto, protocolo o red.",
            )
        try:
            reconfigure_lab_listener(target_listener, previous_listener)
            runtime = get_lab_runtime_status()
            if (
                runtime.get("available") is not True
                or runtime.get("listener_port") != config.port
                or runtime.get("listener_protocol") != config.protocol
                or runtime.get("vpn_network") != config.vpn_network
            ):
                reconfigure_lab_listener(previous_listener, target_listener)
                raise HTTPException(status_code=409, detail="El listener aplicado no coincide con la configuración solicitada.")
        except LabListenerUnavailable as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        except LabControlUnavailable as error:
            try:
                reconfigure_lab_listener(previous_listener, target_listener)
            except LabListenerUnavailable:
                pass
            raise HTTPException(status_code=503, detail="No se pudo confirmar el nuevo listener; se solicitó restaurar el anterior.") from error

    try:
        apply_lab_server_policy(
            dns_servers=config.dns_servers,
            routes=config.routes,
            internet_routing=config.internet_routing,
            confirm_disconnect=payload.confirm_disconnect,
        )
    except LabControlUnavailable as error:
        if listener_changed:
            try:
                reconfigure_lab_listener(previous_listener, target_listener)
            except LabListenerUnavailable:
                pass
        raise HTTPException(status_code=503, detail="El servicio OpenVPN no está disponible.") from error
    except LabControlError as error:
        if listener_changed:
            try:
                reconfigure_lab_listener(previous_listener, target_listener)
            except LabListenerUnavailable:
                pass
        raise HTTPException(status_code=409, detail=str(error)) from error

    applied_at = datetime.now(timezone.utc)
    actor = str(user.get("username") or user.get("id") or "admin")
    with closing(open_database()) as connection:
        with connection:
            connection.execute(
                """
                INSERT INTO server_config_active (id, config_json, applied_at, applied_by)
                VALUES (1, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    config_json = excluded.config_json,
                    applied_at = excluded.applied_at,
                    applied_by = excluded.applied_by
                """,
                (config.model_dump_json(), applied_at.isoformat(), actor),
            )
            connection.execute(
                "INSERT INTO server_config_events (event_type, actor, created_at) VALUES ('server_config.activated', ?, ?)",
                (actor, applied_at.isoformat()),
            )
            connection.execute(
                "UPDATE portal_initial_setup SET vpn_configured = 1, updated_at = ? WHERE id = 1 AND completed_at IS NULL",
                (applied_at.isoformat(),),
            )
        return load_server_config_state(connection)
