"""Local certificate authority for HTTPS server certificates. Never export the CA key."""
from contextlib import closing
from pathlib import Path
import ipaddress
import os
import re
import secrets
import shutil
import ssl
import subprocess
import tempfile

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from app.auth import DATABASE_PATH, connect_database, record_audit, require_csrf, require_roles

router = APIRouter(prefix="/api/internal-ca", tags=["internal-ca"])
CA_DIR = DATABASE_PATH.parent / "internal-ca"
OPENSSL = "/usr/bin/openssl"

def openssl(*args: str) -> str:
    try:
        result = subprocess.run([OPENSSL, *args], capture_output=True, text=True, timeout=90, check=True)
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError) as error:
        raise HTTPException(status_code=503, detail="No se pudo completar la operación de certificados.") from error

def ca_ready() -> bool:
    return (CA_DIR / "ca.crt").is_file() and (CA_DIR / "ca.key").is_file()

def ca_info() -> dict:
    if not ca_ready():
        return {"configured": False}
    fingerprint = openssl("x509", "-in", str(CA_DIR / "ca.crt"), "-noout", "-fingerprint", "-sha256")
    expiry = openssl("x509", "-in", str(CA_DIR / "ca.crt"), "-noout", "-enddate")
    return {"configured": True, "fingerprint": fingerprint.partition("=")[2], "expires": expiry.partition("=")[2]}

def audit(user: dict, action: str, details: dict | None = None) -> None:
    with closing(connect_database()) as db, db:
        record_audit(db, user["username"], action, "CA interna", details or {})

def admin_request(user: dict) -> None:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Solo los administradores pueden gestionar la CA.")

def no_store(data: dict) -> JSONResponse:
    return JSONResponse(data, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})

@router.get("")
def get_ca(user: dict = Depends(require_roles("admin"))):
    return no_store(ca_info())

@router.post("")
def create_ca(user: dict = Depends(require_csrf)):
    admin_request(user)
    if CA_DIR.exists():
        raise HTTPException(status_code=409, detail="Ya existe una CA interna. Se conserva para evitar invalidar futuras emisiones.")
    CA_DIR.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".internal-ca-", dir=CA_DIR.parent))
    try:
        os.chmod(stage, 0o700)
        openssl("req", "-x509", "-newkey", "rsa:3072", "-nodes", "-keyout", str(stage / "ca.key"),
                "-out", str(stage / "ca.crt"), "-days", "3650", "-sha256",
                "-subj", "/CN=OpenVPN Manager Internal CA",
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        os.chmod(stage / "ca.key", 0o600)
        os.chmod(stage / "ca.crt", 0o644)
        try:
            os.rename(stage, CA_DIR)
        except OSError as error:
            raise HTTPException(status_code=409, detail="No se pudo crear la CA. Comprueba si ya existe.") from error
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    audit(user, "internal_ca.created")
    return no_store(ca_info())

@router.get("/certificate")
def download_ca(user: dict = Depends(require_roles("admin"))):
    if not ca_ready():
        raise HTTPException(status_code=404, detail="Primero crea la CA interna.")
    return Response((CA_DIR / "ca.crt").read_text(), media_type="application/x-pem-file",
                    headers={"Content-Disposition": 'attachment; filename="openvpn-internal-ca.crt"',
                             "Cache-Control": "no-store"})

class IssueRequest(BaseModel):
    names: list[str] = Field(min_length=1, max_length=20)

def san_entries(names: list[str]) -> list[str]:
    result = []
    for raw in names:
        name = raw.strip()
        try:
            address = ipaddress.ip_address(name)
            item = "IP:" + str(address)
        except ValueError:
            try:
                dns = name.rstrip(".").encode("idna").decode("ascii").lower()
            except UnicodeError as error:
                raise HTTPException(status_code=422, detail="Nombre DNS no válido.") from error
            if len(dns) > 253 or not dns or any(
                not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                for label in dns.split(".")
            ):
                raise HTTPException(status_code=422, detail="Introduce nombres DNS o IP válidos, sin puerto ni URL.")
            item = "DNS:" + dns
        if item not in result:
            result.append(item)
    return result

@router.post("/issue")
def issue_certificate(payload: IssueRequest, request: Request, user: dict = Depends(require_csrf)):
    admin_request(user)
    if request.url.scheme != "https":
        raise HTTPException(status_code=400, detail="La clave privada solo se entrega mediante HTTPS.")
    if not ca_ready():
        raise HTTPException(status_code=409, detail="Primero crea la CA interna.")
    entries = san_entries(payload.names)
    expiry = openssl("x509", "-in", str(CA_DIR / "ca.crt"), "-noout", "-enddate").partition("=")[2]
    try:
        import time
        days = int((ssl.cert_time_to_seconds(expiry) - time.time()) // 86400)
    except ValueError as error:
        raise HTTPException(status_code=503, detail="No se pudo consultar la vigencia de la CA.") from error
    if days < 2:
        raise HTTPException(status_code=409, detail="La CA ha caducado o está próxima a caducar.")
    with tempfile.TemporaryDirectory(prefix="openvpn-cert-") as tmp:
        p = Path(tmp)
        openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", str(p / "server.key"),
                "-out", str(p / "server.csr"), "-subj", "/CN=OpenVPN Internal Server")
        ext = p / "extensions.cnf"
        ext.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
                       "extendedKeyUsage=serverAuth\nsubjectAltName=" + ",".join(entries) +
                       "\nauthorityKeyIdentifier=keyid,issuer\n")
        openssl("x509", "-req", "-in", str(p / "server.csr"), "-CA", str(CA_DIR / "ca.crt"),
                "-CAkey", str(CA_DIR / "ca.key"), "-set_serial", str(secrets.randbits(159) or 1),
                "-out", str(p / "server.crt"), "-days", str(min(365, days - 1)), "-sha256", "-extfile", str(ext))
        cert = (p / "server.crt").read_text() + (CA_DIR / "ca.crt").read_text()
        key = (p / "server.key").read_text()
    audit(user, "internal_ca.certificate_issued", {"names": entries})
    return no_store({"certificate_pem": cert, "private_key_pem": key})
