from __future__ import annotations

import ipaddress
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator, model_validator

DATABASE_PATH = Path(os.getenv("OPENVPN_MANAGER_DB_PATH", str(Path(__file__).resolve().parent.parent / "data" / "openvpn_manager_dev.sqlite3")))
SESSION_COOKIE = "ovpn_manager_session"
CSRF_COOKIE = "ovpn_manager_csrf"
SESSION_TTL_SECONDS = 8 * 60 * 60
COOKIE_SECURE = os.getenv("OPENVPN_COOKIE_SECURE", "false").lower() in {"1", "true", "yes"}
ROLES = ("admin", "operator", "viewer")
router = APIRouter(tags=["authentication"])


def connect_database() -> sqlite3.Connection:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_auth_schema() -> None:
    with closing(connect_database()) as connection, connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('admin', 'operator', 'viewer')),
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL
        )""")
        connection.execute("""CREATE TABLE IF NOT EXISTS auth_sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            csrf_hash TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL
        )""")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_auth_sessions_user ON auth_sessions(user_id)")
        connection.execute("""CREATE TABLE IF NOT EXISTS auth_login_attempts (
            username TEXT PRIMARY KEY COLLATE NOCASE, failures INTEGER NOT NULL, locked_until INTEGER NOT NULL
        )""")
        connection.execute("""CREATE TABLE IF NOT EXISTS admin_audit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, actor_username TEXT, event_type TEXT NOT NULL,
            target_username TEXT, details_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL
        )""")


        connection.execute("""CREATE TABLE IF NOT EXISTS portal_initial_setup (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            vpn_configured INTEGER NOT NULL DEFAULT 0 CHECK (vpn_configured IN (0, 1)),
            completed_at TEXT,
            updated_at TEXT NOT NULL
        )""")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_username(username: str) -> str:
    value = username.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,63}", value):
        raise ValueError("El usuario debe tener entre 3 y 64 caracteres: letras, números, punto, guion o guion bajo.")
    return value


def validate_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("La contraseña debe tener al menos 12 caracteres.")
    if len(password) > 128:
        raise ValueError("La contraseña no puede superar 128 caracteres.")
    return password


def hash_password(password: str) -> str:
    validate_password(password)
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**15, r=8, p=1, dklen=32, maxmem=128 * 1024 * 1024)
    return "scrypt$32768$8$1$" + base64.urlsafe_b64encode(salt).decode() + "$" + base64.urlsafe_b64encode(derived).decode()


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, n, r, p, salt_text, expected_text = stored_hash.split("$")
        if algorithm != "scrypt":
            return False
        salt = base64.urlsafe_b64decode(salt_text.encode())
        expected = base64.urlsafe_b64decode(expected_text.encode())
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=int(n), r=int(r), p=int(p), dklen=len(expected), maxmem=128 * 1024 * 1024)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def public_user(row: sqlite3.Row | dict) -> dict:
    return {"id": int(row["id"]), "username": row["username"], "role": row["role"],
            "is_active": bool(row["is_active"]), "created_at": row["created_at"]}


def record_audit(connection: sqlite3.Connection, actor: str | None, event_type: str,
                  target: str | None = None, details: dict | None = None) -> None:
    connection.execute("""INSERT INTO admin_audit_events
        (actor_username, event_type, target_username, details_json, created_at) VALUES (?, ?, ?, ?, ?)""",
        (actor, event_type, target, json.dumps(details or {}, ensure_ascii=False, sort_keys=True), utc_now()))


def has_users() -> bool:
    with closing(connect_database()) as connection:
        return connection.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def create_initial_admin(username: str, password: str) -> None:
    username = normalize_username(username)
    password_hash = hash_password(password)
    with closing(connect_database()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        if connection.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            raise RuntimeError("Ya existe al menos un usuario; el alta inicial solo se permite una vez.")
        connection.execute("INSERT INTO users (username, password_hash, role, is_active, created_at) VALUES (?, ?, 'admin', 1, ?)",
                           (username, password_hash, utc_now()))
        record_audit(connection, None, "user.bootstrap", username, {"role": "admin"})
        connection.execute(
            """
            INSERT INTO portal_initial_setup (id, vpn_configured, completed_at, updated_at)
            VALUES (1, 0, NULL, ?)
            ON CONFLICT(id) DO UPDATE SET
                vpn_configured = 0,
                completed_at = NULL,
                updated_at = excluded.updated_at
            """,
            (utc_now(),),
        )


def current_user(request: Request) -> dict:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Inicia sesión para continuar.")
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with closing(connect_database()) as connection:
        row = connection.execute("""SELECT s.token_hash, s.csrf_hash, s.expires_at, u.id, u.username, u.role, u.is_active
            FROM auth_sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?""", (token_hash,)).fetchone()
        if row is None or not row["is_active"]:
            raise HTTPException(status_code=401, detail="La sesión ha caducado. Inicia sesión de nuevo.")
        if int(row["expires_at"]) <= int(time.time()):
            connection.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (token_hash,))
            raise HTTPException(status_code=401, detail="La sesión ha caducado. Inicia sesión de nuevo.")
        csrf_cookie = request.cookies.get(CSRF_COOKIE, "")
        csrf_valid = bool(csrf_cookie) and hmac.compare_digest(hashlib.sha256(csrf_cookie.encode()).hexdigest(), row["csrf_hash"])
        return {"id": int(row["id"]), "username": row["username"], "role": row["role"],
                "token_hash": token_hash, "csrf_hash": row["csrf_hash"],
                "csrf_token": csrf_cookie if csrf_valid else ""}


def require_csrf(request: Request, user: dict = Depends(current_user)) -> dict:
    provided = request.headers.get("X-CSRF-Token", "")
    cookie = request.cookies.get(CSRF_COOKIE, "")
    if not provided or not cookie or not hmac.compare_digest(provided, cookie) or not hmac.compare_digest(
        hashlib.sha256(cookie.encode()).hexdigest(), user["csrf_hash"]
    ):
        raise HTTPException(status_code=403, detail="La solicitud no superó la verificación de seguridad. Recarga la página.")
    return user


def require_roles(*roles: str):
    def dependency(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(status_code=403, detail="Tu cuenta no tiene permiso para esta acción.")
        return user
    return dependency


def ensure_setup_complete() -> None:
    if not has_users():
        raise HTTPException(status_code=428, detail="No hay administrador inicial. Ejecuta el asistente de alta en la VM.")


def session_payload(user: sqlite3.Row | dict, csrf_token: str) -> dict:
    return {"user": {"id": int(user["id"]), "username": user["username"], "role": user["role"]},
            "csrf_token": csrf_token}


def set_session_cookies(response: Response, token: str, csrf_token: str) -> None:
    response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_TTL_SECONDS, httponly=True, secure=COOKIE_SECURE,
                        samesite="strict", path="/")
    response.set_cookie(CSRF_COOKIE, csrf_token, max_age=SESSION_TTL_SECONDS, httponly=False, secure=COOKIE_SECURE,
                        samesite="strict", path="/")


class LoginPayload(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("username")
    @classmethod
    def clean_username(cls, value: str) -> str:
        return normalize_username(value)


class SetupPayload(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("username")
    @classmethod
    def clean_username(cls, value: str) -> str:
        return normalize_username(value)

    @field_validator("password")
    @classmethod
    def check_password(cls, value: str) -> str:
        return validate_password(value)


class UserCreatePayload(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=12, max_length=128)
    role: Literal["admin", "operator", "viewer"]

    @field_validator("username")
    @classmethod
    def clean_username(cls, value: str) -> str:
        return normalize_username(value)

    @field_validator("password")
    @classmethod
    def check_password(cls, value: str) -> str:
        return validate_password(value)


class UserUpdatePayload(BaseModel):
    role: Literal["admin", "operator", "viewer"] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=128)

    @field_validator("password")
    @classmethod
    def check_password(cls, value: str | None) -> str | None:
        return validate_password(value) if value is not None else None

    @model_validator(mode="after")
    def require_changes(self):
        if self.role is None and self.is_active is None and self.password is None:
            raise ValueError("Indica al menos un cambio.")
        return self


@router.get("/api/auth/session")
def get_session(request: Request) -> dict:
    ensure_setup_complete()
    user = current_user(request)
    if not user["csrf_token"]:
        raise HTTPException(status_code=401, detail="La sesión necesita renovarse. Inicia sesión de nuevo.")
    return {"user": {"id": user["id"], "username": user["username"], "role": user["role"]},
            "csrf_token": user["csrf_token"]}


def _is_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _is_private_network_host(host: str | None) -> bool:
    if not host:
        return False
    if host.lower() == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
        return address.is_loopback or address.is_private
    except ValueError:
        return False


def _origin_matches_request(request: Request, origin) -> bool:
    try:
        request_host = urlsplit(f"//{request.headers.get('host', '')}")
        request_scheme = request.headers.get("x-forwarded-proto", request.url.scheme).split(",", 1)[0].strip().lower()
        if (
            request_scheme not in {"http", "https"}
            or origin.scheme.lower() != request_scheme
            or not origin.hostname
            or not request_host.hostname
        ):
            return False
        default_port = 443 if request_scheme == "https" else 80
        forwarded_port = request.headers.get("x-forwarded-port", "").strip()
        request_port = int(forwarded_port) if forwarded_port else (request_host.port or default_port)
        origin_port = origin.port or default_port
        return origin.hostname.casefold() == request_host.hostname.casefold() and origin_port == request_port
    except ValueError:
        return False


@router.post("/api/auth/setup", status_code=status.HTTP_201_CREATED)
def setup_first_admin(payload: SetupPayload, request: Request, response: Response) -> dict:
    client_host = request.client.host if request.client else None
    origin = urlsplit(request.headers.get("origin", ""))
    if _is_loopback_host(client_host):
        proxy_client_host = request.headers.get("x-real-ip", "").strip()
        if proxy_client_host:
            client_host = proxy_client_host
    if (
        not _is_private_network_host(client_host)
        or origin.scheme not in {"http", "https"}
        or not _origin_matches_request(request, origin)
    ):
        raise HTTPException(status_code=403, detail="El alta inicial solo se permite desde este equipo o una red privada del mismo sitio.")
    if has_users():
        raise HTTPException(status_code=409, detail="El administrador inicial ya está creado.")
    try:
        create_initial_admin(payload.username, payload.password)
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(24)
    now = int(time.time())
    with closing(connect_database()) as connection, connection:
        user = connection.execute("SELECT * FROM users WHERE username = ?", (payload.username,)).fetchone()
        if user is None:
            raise HTTPException(status_code=500, detail="No se pudo iniciar la sesión del administrador.")
        connection.execute(
            "INSERT INTO auth_sessions (token_hash, user_id, csrf_hash, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
            (hashlib.sha256(token.encode()).hexdigest(), user["id"], hashlib.sha256(csrf_token.encode()).hexdigest(), now, now + SESSION_TTL_SECONDS),
        )
        record_audit(connection, user["username"], "login.succeeded", user["username"])
    set_session_cookies(response, token, csrf_token)
    return session_payload(user, csrf_token)


@router.get("/api/auth/setup/status")
def get_initial_setup_status(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "admin":
        return {"required": False, "vpn_configured": False}
    with closing(connect_database()) as connection:
        row = connection.execute(
            "SELECT vpn_configured, completed_at FROM portal_initial_setup WHERE id = 1"
        ).fetchone()
    if row is None:
        return {"required": False, "vpn_configured": False}
    return {
        "required": row["completed_at"] is None,
        "vpn_configured": bool(row["vpn_configured"]),
    }


@router.post("/api/auth/setup/complete")
def complete_initial_setup(
    user: dict = Depends(require_roles("admin")),
    _: None = Depends(require_csrf),
) -> dict:
    completed_at = utc_now()
    with closing(connect_database()) as connection, connection:
        row = connection.execute(
            "SELECT vpn_configured, completed_at FROM portal_initial_setup WHERE id = 1"
        ).fetchone()
        if row is None:
            return {"required": False, "completed": True}
        if not row["vpn_configured"]:
            raise HTTPException(
                status_code=409,
                detail="Aplica primero la configuración del servidor VPN.",
            )
        connection.execute(
            "UPDATE portal_initial_setup SET completed_at = ?, updated_at = ? WHERE id = 1",
            (completed_at, completed_at),
        )
        record_audit(connection, user["username"], "portal.initial_setup_completed", "portal")
    return {"required": False, "completed": True}


@router.post("/api/auth/login")
def login(payload: LoginPayload, request: Request, response: Response) -> dict:
    ensure_setup_complete()
    now = int(time.time())
    with closing(connect_database()) as connection:
        attempt = connection.execute("SELECT failures, locked_until FROM auth_login_attempts WHERE username = ?", (payload.username,)).fetchone()
        if attempt and int(attempt["locked_until"]) > now:
            raise HTTPException(status_code=429, detail="Demasiados intentos. Espera unos minutos antes de probar otra vez.")
        user = connection.execute("SELECT * FROM users WHERE username = ?", (payload.username,)).fetchone()
        stored_hash = user["password_hash"] if user else hash_password("OpenVPN-Manager-dummy-password")
        valid = verify_password(payload.password, stored_hash)
        if not user or not user["is_active"] or not valid:
            with connection:
                failures = int(attempt["failures"]) + 1 if attempt else 1
                locked_until = now + 300 if failures >= 8 else 0
            connection.execute("""INSERT INTO auth_login_attempts (username, failures, locked_until) VALUES (?, ?, ?)
                ON CONFLICT(username) DO UPDATE SET failures=excluded.failures, locked_until=excluded.locked_until""",
                (payload.username, failures, locked_until))
            record_audit(connection, payload.username, "login.failed", payload.username)
            raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos.")
        token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(24)
        with connection:
            connection.execute("DELETE FROM auth_login_attempts WHERE username = ?", (payload.username,))
            connection.execute("DELETE FROM auth_sessions WHERE user_id = ? AND expires_at <= ?", (user["id"], now))
            connection.execute("INSERT INTO auth_sessions (token_hash, user_id, csrf_hash, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
                               (hashlib.sha256(token.encode()).hexdigest(), user["id"],
                                hashlib.sha256(csrf_token.encode()).hexdigest(), now, now + SESSION_TTL_SECONDS))
            record_audit(connection, user["username"], "login.succeeded", user["username"])
    set_session_cookies(response, token, csrf_token)
    return session_payload(user, csrf_token)


@router.post("/api/auth/logout")
def logout(response: Response, user: dict = Depends(require_csrf)) -> dict:
    with closing(connect_database()) as connection, connection:
        record_audit(connection, user["username"], "logout", user["username"])
        connection.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (user["token_hash"],))
    response.delete_cookie(SESSION_COOKIE, path="/", secure=COOKIE_SECURE, httponly=True, samesite="strict")
    response.delete_cookie(CSRF_COOKIE, path="/", secure=COOKIE_SECURE, httponly=False, samesite="strict")
    return {"status": "signed_out"}


@router.get("/api/admin/users")
def list_users(_: dict = Depends(require_roles("admin"))) -> list[dict]:
    with closing(connect_database()) as connection:
        rows = connection.execute("SELECT id, username, role, is_active, created_at FROM users ORDER BY username COLLATE NOCASE").fetchall()
    return [public_user(row) for row in rows]


@router.post("/api/admin/users", status_code=status.HTTP_201_CREATED)
def create_user(payload: UserCreatePayload, user: dict = Depends(require_csrf)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Solo un administrador puede gestionar usuarios.")
    try:
        with closing(connect_database()) as connection, connection:
            cursor = connection.execute("INSERT INTO users (username, password_hash, role, is_active, created_at) VALUES (?, ?, ?, 1, ?)",
                                        (payload.username, hash_password(payload.password), payload.role, utc_now()))
            record_audit(connection, user["username"], "user.created", payload.username, {"role": payload.role})
            row = connection.execute("SELECT id, username, role, is_active, created_at FROM users WHERE id = ?", (cursor.lastrowid,)).fetchone()
    except sqlite3.IntegrityError as error:
        raise HTTPException(status_code=409, detail="Ese nombre de usuario ya existe.") from error
    return public_user(row)


@router.patch("/api/admin/users/{user_id}")
def update_user(user_id: int, payload: UserUpdatePayload, user: dict = Depends(require_csrf)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Solo un administrador puede gestionar usuarios.")
    with closing(connect_database()) as connection:
        connection.execute("BEGIN IMMEDIATE")
        target = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if target is None:
            connection.rollback()
            raise HTTPException(status_code=404, detail="No se encontró el usuario.")
        next_role = payload.role or target["role"]
        next_active = payload.is_active if payload.is_active is not None else bool(target["is_active"])
        if not next_active and target["id"] == user["id"]:
            connection.rollback()
            raise HTTPException(status_code=409, detail="No puedes desactivar la cuenta con la que has iniciado sesión.")
        if target["role"] == "admin" and target["is_active"] and (next_role != "admin" or not next_active):
            other_admin = connection.execute("SELECT 1 FROM users WHERE role='admin' AND is_active=1 AND id<>? LIMIT 1", (user_id,)).fetchone()
            if other_admin is None:
                connection.rollback()
                raise HTTPException(status_code=409, detail="No puedes quitar o desactivar al último administrador activo.")
        assignments = ["role = ?", "is_active = ?"]
        values: list = [next_role, int(next_active)]
        if payload.password is not None:
            assignments.append("password_hash = ?")
            values.append(hash_password(payload.password))
        values.append(user_id)
        connection.execute(f"UPDATE users SET {', '.join(assignments)} WHERE id = ?", values)
        if not next_active or payload.password is not None:
            connection.execute("DELETE FROM auth_sessions WHERE user_id = ?", (user_id,))
        details = {"role": next_role, "is_active": next_active}
        if payload.password is not None:
            details["password_reset"] = True
        record_audit(connection, user["username"], "user.updated", target["username"], details)
        connection.commit()
        row = connection.execute("SELECT id, username, role, is_active, created_at FROM users WHERE id = ?", (user_id,)).fetchone()
    return public_user(row)


@router.delete("/api/admin/users/{user_id}")
def delete_user(user_id: int, user: dict = Depends(require_csrf)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Solo un administrador puede gestionar usuarios.")

    with closing(connect_database()) as connection:
        connection.execute("BEGIN IMMEDIATE")
        target = connection.execute(
            "SELECT id, username, role, is_active FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if target is None:
            connection.rollback()
            raise HTTPException(status_code=404, detail="No se encontró el usuario.")
        if target["id"] == user["id"]:
            connection.rollback()
            raise HTTPException(status_code=409, detail="No puedes eliminar la cuenta con la que has iniciado sesión.")
        if target["role"] == "admin" and target["is_active"]:
            active_admins = connection.execute(
                "SELECT COUNT(*) AS total FROM users WHERE role = 'admin' AND is_active = 1"
            ).fetchone()["total"]
            if active_admins <= 1:
                connection.rollback()
                raise HTTPException(status_code=409, detail="No puedes eliminar el último administrador activo.")

        connection.execute("DELETE FROM auth_sessions WHERE user_id = ?", (user_id,))
        connection.execute("DELETE FROM auth_login_attempts WHERE username = ?", (target["username"],))
        record_audit(
            connection,
            user["username"],
            "user.deleted",
            target["username"],
            {"role": target["role"], "was_active": bool(target["is_active"])},
        )
        connection.execute("DELETE FROM users WHERE id = ?", (user_id,))
        connection.commit()

    return {"deleted": True, "username": target["username"]}


@router.get("/api/admin/audit-events")
def list_admin_audit_events(limit: int = 50, _: dict = Depends(require_roles("admin"))) -> list[dict]:
    safe_limit = max(1, min(limit, 100))
    with closing(connect_database()) as connection:
        rows = connection.execute("""SELECT id, actor_username, event_type, target_username, details_json, created_at
            FROM admin_audit_events ORDER BY id DESC LIMIT ?""", (safe_limit,)).fetchall()
    return [{"id": row["id"], "actor_username": row["actor_username"],
             "event_type": row["event_type"], "target_username": row["target_username"],
             "details": json.loads(row["details_json"]), "created_at": row["created_at"]}
            for row in rows]
