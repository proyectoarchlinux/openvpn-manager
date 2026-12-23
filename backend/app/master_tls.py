from pathlib import Path
import ssl, re, os, tempfile, urllib.request, urllib.error
from urllib.parse import urlsplit
from app.database import DATABASE_PATH

CA_PATH = DATABASE_PATH.parent / "master-trusted-ca.pem"
PEM_BLOCK = re.compile(r"-----BEGIN CERTIFICATE-----\s+[A-Za-z0-9+/=\s]+-----END CERTIFICATE-----")

def validate_ca(pem: str) -> str:
    if len(pem.encode("utf-8")) > 65536 or not pem.strip():
        raise ValueError("La CA debe ser un certificado PEM de hasta 64 KiB.")
    blocks = PEM_BLOCK.findall(pem)
    if not blocks or PEM_BLOCK.sub("", pem).strip():
        raise ValueError("Introduce únicamente certificados PEM, sin claves privadas.")
    normalized = "\n".join(blocks) + "\n"
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cadata=normalized)
    except (ssl.SSLError, ValueError) as error:
        raise ValueError("No se pudo interpretar el certificado PEM.") from error
    return normalized

def write_ca(pem: str) -> None:
    normalized = validate_ca(pem)
    CA_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".master-ca-", dir=CA_PATH.parent)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as output:
            output.write(normalized)
            output.flush()
            os.fsync(output.fileno())
        os.replace(name, CA_PATH)
    finally:
        if os.path.exists(name):
            os.unlink(name)

def master_ssl_context() -> ssl.SSLContext:
    context = ssl.create_default_context()
    configured = os.getenv("OPENVPN_MASTER_CA_FILE")
    if configured:
        context.load_verify_locations(cafile=configured)
    if CA_PATH.exists():
        context.load_verify_locations(cafile=str(CA_PATH))
    return context

def tls_error_message(error: BaseException) -> str:
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    if isinstance(reason, ssl.SSLCertVerificationError):
        code = getattr(reason, "verify_code", None)
        if code in (62, 64):
            return "El nombre o la IP no coincide con el certificado HTTPS del Master. Usa un nombre o IP incluido en su certificado."
        if code in (9, 10):
            return "El certificado del Master aún no es válido o ha caducado. Revisa también la fecha del sistema."
        return "No se pudo validar la autoridad del certificado del Master. Comprueba su cadena o instala su CA privada de confianza."
    if isinstance(reason, ssl.SSLError):
        return "No se pudo negociar HTTPS con el Master."
    return "No se pudo acceder al Master. Comprueba DNS, dirección, puerto y conectividad."

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def test_master_tls(url: str) -> dict:
    if urlsplit(url).scheme.lower() != "https":
        return {"ok": False, "message": "Guarda primero una dirección HTTPS del Master."}
    try:
        context = master_ssl_context()
        parsed = urlsplit(url)
        # TLS handshake only. No token, cookies or HTTP data are sent.
        import socket
        with socket.create_connection((parsed.hostname, parsed.port or 443), timeout=8) as sock:
            with context.wrap_socket(sock, server_hostname=parsed.hostname) as tls:
                return {"ok": True, "message": "La conexión HTTPS y el nombre del certificado se han validado correctamente.", "tls_version": tls.version()}
    except (OSError, ValueError, ssl.SSLError) as error:
        return {"ok": False, "message": tls_error_message(error)}
