from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import secrets
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator, model_validator

from app.auth import DATABASE_PATH, connect_database, record_audit, require_csrf, require_roles
from app.master_tls import CA_PATH, test_master_tls, write_ca


router = APIRouter(prefix="/api/connectivity", tags=["connectivity"])
TOKEN_PATH = DATABASE_PATH.parent / "master-connectivity-token"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def initialize_connectivity_schema() -> None:
    with closing(connect_database()) as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS master_connectivity (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
                site_name TEXT NOT NULL DEFAULT '',
                master_url TEXT NOT NULL DEFAULT '',
                instance_id TEXT NOT NULL UNIQUE,
                credential_hash TEXT,
                credential_created_at TEXT,
                last_contact_at TEXT,
                updated_at TEXT NOT NULL,
                updated_by TEXT
            )"""
        )
        connection.execute(
            "INSERT OR IGNORE INTO master_connectivity (id, instance_id, updated_at) VALUES (1, ?, ?)",
            (str(uuid4()), utc_now()),
        )
        connection.commit()


def load_connectivity_state(connection) -> dict:
    row = connection.execute("SELECT * FROM master_connectivity WHERE id = 1").fetchone()
    if row is None:
        raise HTTPException(status_code=500, detail="No se pudo leer la configuración de conectividad.")
    enabled = bool(row["enabled"])
    has_credential = bool(row["credential_hash"])
    if not enabled:
        connection_state = "disabled"
    elif not has_credential:
        connection_state = "needs_pairing"
    elif row["last_contact_at"]:
        try:
            last_contact = datetime.fromisoformat(row["last_contact_at"])
            last_contact = last_contact.replace(tzinfo=timezone.utc) if last_contact.tzinfo is None else last_contact
            age_seconds = (datetime.now(timezone.utc) - last_contact).total_seconds()
            connection_state = "connected" if age_seconds <= 90 else "awaiting_master"
        except (TypeError, ValueError):
            connection_state = "awaiting_master"
    else:
        connection_state = "awaiting_master"
    return {
        "enabled": enabled,
        "site_name": row["site_name"],
        "master_url": row["master_url"],
        "instance_id": row["instance_id"],
        "credential_ready": has_credential,
        "credential_created_at": row["credential_created_at"],
        "last_contact_at": row["last_contact_at"],
        "status": connection_state,
        "protocol_version": 1,
        "custom_ca_configured": CA_PATH.is_file(),
    }


class MasterConnectivityUpdate(BaseModel):
    enabled: bool
    site_name: str = Field(min_length=1, max_length=64)
    master_url: str = Field(default="", max_length=512)

    @field_validator("site_name")
    @classmethod
    def clean_site_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Escribe el nombre de esta sede.")
        return value

    @field_validator("master_url")
    @classmethod
    def clean_master_url(cls, value: str) -> str:
        value = value.strip()
        if not value:
            return ""
        parsed = urlsplit(value)
        if (
            parsed.scheme.lower() != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("La dirección del Master debe ser una URL HTTPS válida, sin usuario, contraseña ni parámetros.")
        return value.rstrip("/")

    @model_validator(mode="after")
    def require_master_url_when_enabled(self):
        if self.enabled and not self.master_url:
            raise ValueError("Indica primero la dirección HTTPS del Master.")
        return self


@router.get("/master", summary="Consultar conectividad con Master")
def get_master_connectivity(user: dict = Depends(require_roles("admin"))) -> dict:
    initialize_connectivity_schema()
    with closing(connect_database()) as connection:
        return load_connectivity_state(connection)


@router.put("/master", summary="Guardar conectividad con Master")
def update_master_connectivity(
    payload: MasterConnectivityUpdate,
    user: dict = Depends(require_roles("admin")),
    _: dict = Depends(require_csrf),
) -> dict:
    initialize_connectivity_schema()
    with closing(connect_database()) as connection:
        connection.execute(
            """UPDATE master_connectivity
               SET enabled = ?, site_name = ?, master_url = ?, updated_at = ?, updated_by = ?
               WHERE id = 1""",
            (int(payload.enabled), payload.site_name, payload.master_url, utc_now(), user["username"]),
        )
        record_audit(
            connection,
            user["username"],
            "master_connectivity.updated",
            "master",
            {"enabled": payload.enabled, "master_host": urlsplit(payload.master_url).hostname if payload.master_url else None},
        )
        connection.commit()
        return load_connectivity_state(connection)


@router.post("/master/credential", status_code=status.HTTP_201_CREATED, summary="Generar credencial de emparejamiento")
def create_master_credential(
    user: dict = Depends(require_roles("admin")),
    _: dict = Depends(require_csrf),
) -> dict:
    initialize_connectivity_schema()
    with closing(connect_database()) as connection:
        row = connection.execute("SELECT * FROM master_connectivity WHERE id = 1").fetchone()
        if not row["enabled"] or not row["master_url"]:
            raise HTTPException(status_code=409, detail="Guarda y habilita primero la conexión HTTPS con el Master.")
        if row["credential_hash"]:
            raise HTTPException(status_code=409, detail="Ya hay una credencial activa. Revócala antes de generar otra.")
        token = secrets.token_urlsafe(48)
        TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(TOKEN_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as token_file:
            token_file.write(token)
        os.chmod(TOKEN_PATH, 0o600)
        created_at = utc_now()
        connection.execute(
            """UPDATE master_connectivity
               SET credential_hash = ?, credential_created_at = ?, last_contact_at = NULL,
                   updated_at = ?, updated_by = ?
               WHERE id = 1""",
            (hashlib.sha256(token.encode("utf-8")).hexdigest(), created_at, created_at, user["username"]),
        )
        record_audit(connection, user["username"], "master_connectivity.credential_created", "master", {})
        connection.commit()
        pairing = {
            "schema": "openvpn-manager.child-pairing.v1",
            "instance_id": row["instance_id"],
            "site_name": row["site_name"],
            "master_url": row["master_url"],
            "protocol_version": 1,
            "connection_mode": "child_initiated_https",
            "token": token,
        }
        return {"pairing_data": pairing, "credential_created_at": created_at}


@router.delete("/master/credential", summary="Revocar credencial de emparejamiento")
def revoke_master_credential(
    user: dict = Depends(require_roles("admin")),
    _: dict = Depends(require_csrf),
) -> dict:
    initialize_connectivity_schema()
    with closing(connect_database()) as connection:
        connection.execute(
            """UPDATE master_connectivity
               SET enabled = 0, credential_hash = NULL, credential_created_at = NULL,
                   last_contact_at = NULL, updated_at = ?, updated_by = ?
               WHERE id = 1""",
            (utc_now(), user["username"]),
        )
        try:
            TOKEN_PATH.unlink(missing_ok=True)
        except OSError as error:
            raise HTTPException(status_code=500, detail="No se pudo retirar el secreto local de conectividad.") from error
        record_audit(connection, user["username"], "master_connectivity.credential_revoked", "master", {})
        connection.commit()
        return load_connectivity_state(connection)


class MasterCAUpdate(BaseModel):
    certificate_pem: str = Field(min_length=30, max_length=65536)


@router.put("/master/ca", summary="Instalar CA privada de confianza para el Master")
def install_master_ca(payload: MasterCAUpdate, user: dict = Depends(require_roles("admin")),
                      _: dict = Depends(require_csrf)) -> dict:
    try:
        write_ca(payload.certificate_pem)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=500, detail="No se pudo guardar la CA.") from error
    with closing(connect_database()) as connection:
        record_audit(connection, user["username"], "master_connectivity.ca_installed", "master", {})
        connection.commit()
        return load_connectivity_state(connection)


@router.delete("/master/ca", summary="Retirar CA privada de confianza")
def remove_master_ca(user: dict = Depends(require_roles("admin")),
                     _: dict = Depends(require_csrf)) -> dict:
    try:
        CA_PATH.unlink(missing_ok=True)
    except OSError as error:
        raise HTTPException(status_code=500, detail="No se pudo retirar la CA.") from error
    with closing(connect_database()) as connection:
        record_audit(connection, user["username"], "master_connectivity.ca_removed", "master", {})
        connection.commit()
        return load_connectivity_state(connection)


@router.post("/master/test", summary="Comprobar HTTPS del Master")
def test_master_connection(user: dict = Depends(require_roles("admin")),
                           _: dict = Depends(require_csrf)) -> dict:
    with closing(connect_database()) as connection:
        row = connection.execute("SELECT master_url FROM master_connectivity WHERE id=1").fetchone()
    return test_master_tls(row["master_url"] if row else "")
