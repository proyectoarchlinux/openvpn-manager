from __future__ import annotations

import asyncio
import base64
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import ssl
import stat
import urllib.error
import urllib.request

from app.auth import connect_database, record_audit
from app.connectivity import TOKEN_PATH
from app.master_tls import master_ssl_context, tls_error_message
from app.vpn_lab import get_server_runtime_status, profile_path_for, profile_exists

logger = logging.getLogger("openvpn_manager.master_heartbeat")
HEARTBEAT_PATH = "/api/child/v1/heartbeat"
PROTOCOL_VERSION = 1

class _RejectMasterRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open_master_request(request, context, timeout):
    if not request.full_url.lower().startswith("https://"):
        raise ValueError("Master requests require HTTPS.")
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=context), _RejectMasterRedirects()
    )
    return opener.open(request, timeout=timeout)



def _active_server_config(connection) -> dict:
    for table in ("server_config_active", "server_config"):
        try:
            row = connection.execute(f"SELECT config_json FROM {table} WHERE id = 1").fetchone()
        except Exception:
            continue
        if row:
            try:
                value = json.loads(row["config_json"])
                if isinstance(value, dict):
                    return value
            except (TypeError, json.JSONDecodeError):
                pass
    return {}


def _connected_profiles(runtime: dict) -> list[dict[str, str | None]]:
    clients = runtime.get("connected_clients", [])
    if not isinstance(clients, list):
        return []
    try:
        with closing(connect_database()) as connection:
            rows = connection.execute("SELECT id, name FROM clients").fetchall()
        names = {
            "om-" + str(row["id"]).replace("-", "").lower(): str(row["name"])
            for row in rows
        }
    except Exception:
        logger.warning("Could not map connected VPN certificates to client names.")
        names = {}

    profiles: list[dict[str, str | None]] = []
    for client in clients[:1000]:
        if not isinstance(client, dict):
            continue
        common_name = str(client.get("profile_name") or "").strip()
        if not common_name:
            continue
        vpn_address = client.get("vpn_address")
        if not isinstance(vpn_address, str) or len(vpn_address) > 64:
            vpn_address = None
        connected_since = client.get("connected_since")
        if not isinstance(connected_since, str) or len(connected_since) > 64:
            connected_since = None
        profiles.append({
            "profile_name": names.get(common_name, common_name),
            "vpn_address": vpn_address,
            "connected_since": connected_since,
        })
    return profiles


def _initialize_job_receipts() -> None:
    with closing(connect_database()) as connection, connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS master_job_receipts (
            job_id TEXT PRIMARY KEY,
            operation TEXT NOT NULL,
            status TEXT NOT NULL,
            client_id TEXT,
            error_message TEXT,
            updated_at TEXT NOT NULL
        )""")


def _client_inventory() -> list[dict]:
    try:
        with closing(connect_database()) as connection:
            rows = connection.execute("""SELECT c.id, c.name, c.state, c.created_at,
                cc.status AS certificate_status, cc.validity_mode AS certificate_validity_mode,
                cc.validity_days AS certificate_validity_days, cc.expires_at AS certificate_expires_at,
                a.username AS auth_username
                FROM clients AS c
                LEFT JOIN client_credentials AS cc ON cc.client_id=c.id
                LEFT JOIN client_login_auth AS a ON a.client_id=c.id
                WHERE c.mode='development' ORDER BY c.created_at DESC LIMIT 1000""").fetchall()
    except Exception as error:
        logger.warning("Could not read the client inventory for Master (%s).", type(error).__name__)
        return []
    result = []
    for row in rows:
        mode = row["certificate_validity_mode"]
        if mode not in {"days", "indefinite"}:
            mode = None
        try:
            days = int(row["certificate_validity_days"]) if row["certificate_validity_days"] is not None else None
        except (TypeError, ValueError):
            days = None
        result.append({
            "id": str(row["id"]),
            "name": str(row["name"])[:64],
            "state": str(row["state"] or "registered")[:24],
            "created_at": row["created_at"],
            "certificate_status": row["certificate_status"],
            "certificate_validity_mode": mode,
            "certificate_validity_days": days,
            "certificate_expires_at": row["certificate_expires_at"],
            "username_auth_enabled": bool(row["auth_username"]),
        })
    return result


def _current_client_profile_bytes(client_id) -> bytes:
    """Use the same active configuration and refresh path as a local download."""
    from app.main import download_client_profile
    response = download_client_profile(client_id, {"username": "Master", "role": "admin"})
    profile = response.body
    if not profile or len(profile) > 256 * 1024:
        raise RuntimeError("El perfil supera el tamaño permitido.")
    return bytes(profile)


def _remote_client_job_result(job: dict) -> dict:
    job_id = str(job.get("id") or "")
    operation = str(job.get("operation") or "")
    if operation not in {"create_client", "export_client_profile", "revoke_client"} or not job_id:
        return {"success": False, "error": "El tipo de tarea remota no es compatible."}
    try:
        with closing(connect_database()) as connection:
            receipt = connection.execute("SELECT * FROM master_job_receipts WHERE job_id=?", (job_id,)).fetchone()
        if receipt and receipt["status"] == "succeeded" and receipt["client_id"]:
            from uuid import UUID
            client_id = UUID(str(receipt["client_id"]))
            if operation == "revoke_client":
                return {"success": True, "client_id": str(client_id)}
            from app.main import get_client
            client = get_client(client_id, {"username": "Master", "role": "admin"})
            profile_bytes = _current_client_profile_bytes(client_id)
            return {"success": True, "client": client.model_dump(mode="json"),
                    "profile_base64": base64.b64encode(profile_bytes).decode("ascii")}
        if receipt and receipt["status"] == "running":
            return {"success": False, "error": "La tarea quedó interrumpida en la sede; comprueba el cliente antes de volver a intentarlo."}
        if receipt and receipt["status"] == "failed":
            return {"success": False, "error": receipt["error_message"] or "La creación del cliente falló."}
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with closing(connect_database()) as connection, connection:
            connection.execute("INSERT OR REPLACE INTO master_job_receipts (job_id, operation, status, updated_at) VALUES (?, ?, 'running', ?)",
                               (job_id, operation, now))
        if operation == "revoke_client":
            from uuid import UUID
            from app.main import delete_client
            client_id = UUID(str((job.get("payload") or {}).get("client_id")))
            delete_client(client_id, {"username": "Master", "role": "admin"}, None)
            with closing(connect_database()) as connection, connection:
                connection.execute("UPDATE master_job_receipts SET status='succeeded', client_id=?, error_message=NULL, updated_at=? WHERE job_id=?",
                                   (str(client_id), datetime.now(timezone.utc).isoformat(timespec="seconds"), job_id))
            return {"success": True, "client_id": str(client_id)}
        if operation == "export_client_profile":
            from uuid import UUID
            from app.main import get_client
            client_id = UUID(str((job.get("payload") or {}).get("client_id")))
            client = get_client(client_id, {"username": "Master", "role": "admin"})
            profile_bytes = _current_client_profile_bytes(client_id)
            with closing(connect_database()) as connection, connection:
                connection.execute("UPDATE master_job_receipts SET status='succeeded', client_id=?, error_message=NULL, updated_at=? WHERE job_id=?",
                                   (str(client.id), datetime.now(timezone.utc).isoformat(timespec="seconds"), job_id))
            return {"success": True, "client": client.model_dump(mode="json"),
                    "profile_base64": base64.b64encode(profile_bytes).decode("ascii")}
        from app.main import ClientCreate, create_client
        client_payload = ClientCreate.model_validate(job.get("payload") or {})
        client = create_client(client_payload, {"username": "Master", "role": "admin"}, None)
        profile_bytes = _current_client_profile_bytes(client.id)
        with closing(connect_database()) as connection, connection:
            connection.execute("UPDATE master_job_receipts SET status='succeeded', client_id=?, error_message=NULL, updated_at=? WHERE job_id=?",
                               (str(client.id), datetime.now(timezone.utc).isoformat(timespec="seconds"), job_id))
        return {"success": True, "client": client.model_dump(mode="json"),
                "profile_base64": base64.b64encode(profile_bytes).decode("ascii")}
    except Exception as error:
        from fastapi import HTTPException
        message = error.detail if isinstance(error, HTTPException) and isinstance(error.detail, str) else str(error)
        message = (message or "No se pudo crear el cliente en esta sede.")[:500]
        try:
            with closing(connect_database()) as connection, connection:
                connection.execute("INSERT OR REPLACE INTO master_job_receipts (job_id, operation, status, error_message, updated_at) VALUES (?, ?, 'failed', ?, ?)",
                                   (job_id, operation, message, datetime.now(timezone.utc).isoformat(timespec="seconds")))
        except Exception:
            logger.warning("Could not persist the outcome of a Master job (%s).", type(error).__name__)
        return {"success": False, "error": message}


def _send_job_result(master_url: str, token: str, context: ssl.SSLContext, job_id: str, result: dict) -> bool:
    try:
        body = json.dumps(result, separators=(",", ":")).encode("utf-8")
        request = urllib.request.Request(
            master_url.rstrip("/") + "/api/child/v1/jobs/" + job_id + "/result",
            data=body,
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        with _open_master_request(request, context=context, timeout=30) as response:
            accepted = json.loads(response.read(4096).decode("utf-8"))
            return response.status == 200 and accepted.get("status") == "accepted"
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ssl.SSLError, OSError, ValueError):
        logger.warning("Could not deliver a Master job result for job %s.", job_id[:8])
        return False


def _is_master_credential_rejection(error: urllib.error.HTTPError) -> bool:
    """Only invalidate a pairing when the Master explicitly rejects its credential."""
    if error.code != 401:
        return False
    try:
        body = json.loads(error.read(4096).decode("utf-8"))
        return isinstance(body, dict) and body.get("detail") == "La credencial no está vinculada a esta instalación."
    except (OSError, ValueError, UnicodeError):
        return False


def send_heartbeat_once() -> bool:
    """Send one authenticated status heartbeat; never logs or returns the child token."""
    with closing(connect_database()) as connection:
        row = connection.execute("SELECT * FROM master_connectivity WHERE id = 1").fetchone()
        if row is None or not row["enabled"] or not row["credential_hash"] or not row["master_url"]:
            return False
        connectivity = dict(row)
        server_config = _active_server_config(connection)

    try:
        file_stat = TOKEN_PATH.stat()
        if not stat.S_ISREG(file_stat.st_mode) or file_stat.st_mode & 0o077:
            logger.error("Master heartbeat paused: credential file permissions are not private.")
            return False
        token = TOKEN_PATH.read_text(encoding="utf-8").strip()
    except OSError:
        logger.warning("Master heartbeat paused: local credential is unavailable.")
        return False
    if not token or hashlib.sha256(token.encode("utf-8")).hexdigest() != connectivity["credential_hash"]:
        logger.error("Master heartbeat paused: local credential does not match its stored hash.")
        return False

    try:
        runtime = get_server_runtime_status()
    except Exception:
        runtime = {}
    runtime = runtime if isinstance(runtime, dict) else {}
    available = runtime.get("available") is True
    port = runtime.get("listener_port") if available else server_config.get("port")
    protocol = runtime.get("listener_protocol") if available else server_config.get("protocol")
    network = runtime.get("vpn_network") if available else server_config.get("vpn_network")
    active = runtime.get("active_clients", 0) if available else 0
    try:
        active = max(0, min(int(active or 0), 100000))
    except (TypeError, ValueError):
        active = 0
    try:
        port = int(port) if port is not None else None
        if port is not None and not 1 <= port <= 65535:
            port = None
    except (TypeError, ValueError):
        port = None
    if protocol not in {"udp", "tcp"}:
        protocol = None
    if not isinstance(network, str) or len(network) > 43:
        network = None
    openvpn_version = runtime.get("openvpn_title")
    if not isinstance(openvpn_version, str):
        openvpn_version = None

    payload = {
        "instance_id": connectivity["instance_id"],
        "protocol_version": PROTOCOL_VERSION,
        "individual_version": os.getenv("OPENVPN_MANAGER_VERSION", "0.2.0"),
        "service_state": "running" if available else "unknown",
        "vpn_port": port,
        "vpn_protocol": protocol,
        "vpn_network": network,
        "authentication_policy": server_config.get("authentication") if server_config.get("authentication") in {"certificate_only", "certificate_and_password"} else None,
        "clients": _client_inventory(),
        "connected_clients": active,
        "connected_profiles": _connected_profiles(runtime) if available else [],
        "openvpn_version": openvpn_version,
        "capabilities": ["heartbeat.v1", "connected_profiles.v1", "remote_client_create.v1", "remote_client_profile.v1", "remote_client_revoke.v1", "certificate_validity.v1"],
    }
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    url = connectivity["master_url"].rstrip("/") + HEARTBEAT_PATH
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    pending_jobs: list[dict] = []
    try:
        context = master_ssl_context()
        with _open_master_request(request, context=context, timeout=12) as response:
            result = json.loads(response.read(262144).decode("utf-8"))
            if response.status != 200 or result.get("status") != "accepted":
                logger.warning("Master heartbeat returned an unexpected response (%s).", response.status)
                return False
            pending_jobs = result.get("pending_jobs", []) if isinstance(result.get("pending_jobs", []), list) else []
    except urllib.error.HTTPError as error:
        # A 401 before the first successful heartbeat is expected until the
        # administrator imports the one-time pairing block into the Master.
        if connectivity["last_contact_at"] and _is_master_credential_rejection(error):
            with closing(connect_database()) as connection, connection:
                connection.execute(
                    "UPDATE master_connectivity SET credential_hash = NULL, credential_created_at = NULL, last_contact_at = NULL, updated_at = ? WHERE id = 1 AND credential_hash = ?",
                    (datetime.now(timezone.utc).isoformat(timespec="seconds"), connectivity["credential_hash"]),
                )
                record_audit(connection, "system", "master_connectivity.credential_rejected", "master", {})
            try:
                if hashlib.sha256(TOKEN_PATH.read_text(encoding="utf-8").strip().encode("utf-8")).hexdigest() == connectivity["credential_hash"]:
                    TOKEN_PATH.unlink(missing_ok=True)
            except OSError:
                pass
        logger.warning("Master heartbeat was rejected (HTTP %s).", error.code)
        return False
    except (urllib.error.URLError, TimeoutError, ssl.SSLError, OSError, ValueError) as error:
        logger.warning("Master heartbeat could not be delivered: %s", tls_error_message(error))
        return False

    for job in pending_jobs[:1]:
        if not isinstance(job, dict) or not isinstance(job.get("id"), str):
            continue
        job_result = _remote_client_job_result(job)
        if not _send_job_result(connectivity["master_url"], token, context, job["id"], job_result):
            break

    contacted_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(connect_database()) as connection, connection:
        connection.execute(
            "UPDATE master_connectivity SET last_contact_at = ?, updated_at = ? WHERE id = 1 AND credential_hash = ?",
            (contacted_at, contacted_at, connectivity["credential_hash"]),
        )
    return True


async def master_heartbeat_worker() -> None:
    _initialize_job_receipts()
    try:
        interval = int(os.getenv("OPENVPN_MASTER_HEARTBEAT_INTERVAL", "30"))
    except ValueError:
        interval = 30
    interval = max(5, min(interval, 300))
    while True:
        try:
            await asyncio.to_thread(send_heartbeat_once)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.warning("Master heartbeat worker recovered from an error (%s).", type(error).__name__)
        await asyncio.sleep(interval)
