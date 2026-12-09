from __future__ import annotations

import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import socketserver
import stat
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timezone


SOCKET_PATH = Path("/exports/control.sock")
MANAGEMENT_SOCKET_PATH = Path("/var/lib/openvpn/management.sock")
SERVER_CONFIG_PATH = Path("/exports/server.conf")
SERVER_POLICY_PATH = Path("/var/lib/openvpn/manager-policy.conf")
SERVER_POLICY_BACKUPS = Path("/var/lib/openvpn/policy-backups")
EXPORTS_PATH = Path("/exports")
AUTH_PATH = Path("/var/lib/openvpn/pki/client-auth")
PKI_ISSUED_PATH = Path("/var/lib/openvpn/pki/issued")
AUTH_HASH_ITERATIONS = 310000
CLIENT_CREATE = "/usr/local/sbin/openvpn-lab-client-create"
CLIENT_REVOKE = "/usr/local/sbin/openvpn-lab-client-revoke"
COMMON_NAME_PATTERN = re.compile(r"^om-[a-f0-9]{32}$")
DNS_LABEL_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?$")
MAX_REQUEST_BYTES = 4096
MAX_RESPONSE_BYTES = 4096
OPERATION_TIMEOUT_SECONDS = 90
OPERATION_LOCK = threading.Lock()


class RequestError(ValueError):
    pass


def validate_common_name(value: object) -> str:
    if not isinstance(value, str) or not COMMON_NAME_PATTERN.fullmatch(value):
        raise RequestError("Identificador de certificado inválido.")
    return value


def validate_remote_host(value: object) -> str:
    if not isinstance(value, str):
        raise RequestError("La dirección del servidor no es válida.")
    host = value.strip()
    if not host or len(host) > 253 or any(char in host for char in "/\\?#@ "):
        raise RequestError("La dirección del servidor no es válida.")
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        if ":" in host:
            raise RequestError("La dirección del servidor no es válida.")
        normalized = host.rstrip(".")
        labels = normalized.split(".")
        if not normalized or any(
            len(label) > 63 or not DNS_LABEL_PATTERN.fullmatch(label)
            for label in labels
        ):
            raise RequestError("La dirección del servidor no es válida.")
        return normalized


def run_fixed_command(arguments: list[str], env: dict[str, str]) -> str | None:
    try:
        result = subprocess.run(
            arguments,
            env=env,
            capture_output=True,
            text=True,
            timeout=OPERATION_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise RequestError("La operación del laboratorio superó el tiempo permitido.") from error
    if result.returncode == 0:
        return None
    detail = (re.sub(r"[.+*]{32,}", "", result.stderr + "\n" + result.stdout)).strip().replace("\n", " ")
    if not detail:
        detail = "El script del laboratorio terminó con error."
    return detail[-240:]


def _read_management_line(reader) -> str:
    line = reader.readline(4097)
    if not line:
        raise RequestError("OpenVPN cerró el canal de administración.")
    if len(line) > 4096:
        raise RequestError("OpenVPN devolvió una línea de estado demasiado larga.")
    return line.rstrip("\r\n")


def _read_management_status(reader) -> list[str]:
    lines: list[str] = []
    total_bytes = 0
    while True:
        line = _read_management_line(reader)
        total_bytes += len(line.encode("utf-8")) + 1
        if total_bytes > 65536:
            raise RequestError("El estado de OpenVPN supera el límite permitido.")
        if line == "END":
            return lines
        lines.append(line)


def _client_is_connected(status_lines: list[str], common_name: str) -> bool:
    in_text_client_list = False
    for line in status_lines:
        if line.startswith("CLIENT_LIST\t"):
            fields = line.split("\t")
            if len(fields) > 1 and fields[1] == common_name:
                return True
        if line.startswith("CLIENT_LIST,"):
            fields = line.split(",")
            if len(fields) > 1 and fields[1] == common_name:
                return True
        if line.startswith("Common Name,"):
            in_text_client_list = True
            continue
        if line == "ROUTING TABLE":
            in_text_client_list = False
            continue
        if in_text_client_list and line.split(",", 1)[0] == common_name:
            return True
    return False


def disconnect_active_client(common_name: str) -> bool:
    """Kill only this client's active session through the private Unix socket."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(5)
            connection.connect(str(MANAGEMENT_SOCKET_PATH))
            with connection.makefile("r", encoding="utf-8", errors="replace") as reader:
                greeting = _read_management_line(reader)
                if not greeting.startswith(">INFO:OpenVPN Management Interface Version"):
                    raise RequestError("OpenVPN no inició el canal de administración esperado.")
                connection.sendall(b"status 3\n")
                status_lines = _read_management_status(reader)
                if not _client_is_connected(status_lines, common_name):
                    return False
                connection.sendall(f"kill {common_name}\n".encode("ascii"))
                for _ in range(16):
                    response = _read_management_line(reader)
                    if response.startswith(">INFO:"):
                        continue
                    if response.startswith("SUCCESS:") and common_name in response:
                        return True
                    if response.startswith("ERROR:"):
                        if "not found" in response.lower():
                            return False
                        raise RequestError("OpenVPN no pudo cerrar la sesión activa del cliente.")
                raise RequestError("OpenVPN no confirmó el cierre de la sesión activa.")
    except (OSError, TimeoutError) as error:
        raise RequestError(
            "El certificado ya se revocó, pero no se pudo comprobar o cerrar la sesión activa."
        ) from error


def read_runtime_status() -> dict[str, object]:
    try:
        config_text = SERVER_CONFIG_PATH.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise RequestError("No se pudo leer la configuración del laboratorio.") from error

    directives: dict[str, list[str]] = {}
    for raw_line in config_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        words = line.split()
        directives[words[0].lower()] = words[1:]

    try:
        port = int(directives["port"][0])
        protocol = directives["proto"][0].lower()
        server_values = directives["server"]
        network = ipaddress.ip_network(f"{server_values[0]}/{server_values[1]}", strict=False)
    except (KeyError, IndexError, ValueError) as error:
        raise RequestError("La configuración del laboratorio no tiene listener o red VPN válidos.") from error

    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(5)
            connection.connect(str(MANAGEMENT_SOCKET_PATH))
            with connection.makefile("r", encoding="utf-8", errors="replace") as reader:
                greeting = _read_management_line(reader)
                if not greeting.startswith(">INFO:OpenVPN Management Interface Version"):
                    raise RequestError("OpenVPN no respondió por el canal de administración esperado.")
                connection.sendall(b"status 3\n")
                status_lines = _read_management_status(reader)
    except (OSError, TimeoutError) as error:
        raise RequestError("El servicio OpenVPN del laboratorio no está disponible.") from error

    client_headers = next(
        (line.split("\t")[2:] for line in status_lines if line.startswith("HEADER\tCLIENT_LIST\t")),
        [],
    )
    connected_clients = []
    for line in status_lines:
        if not line.startswith("CLIENT_LIST\t"):
            continue
        fields = line.split("\t")
        client_data = dict(zip(client_headers, fields[1:])) if client_headers else {}
        profile_name = (client_data.get("Common Name") or (fields[1] if len(fields) > 1 else "")).strip()
        if not profile_name:
            continue
        connected_clients.append({
            "profile_name": profile_name,
            "vpn_address": client_data.get("Virtual Address") or None,
            "source_address": client_data.get("Real Address") or None,
            "connected_since": client_data.get("Connected Since") or None,
        })
    active_clients = len(connected_clients)
    title = next((line.split("\t", 1)[1] for line in status_lines if line.startswith("TITLE\t")), None)
    normalized_protocol = "tcp" if protocol.startswith("tcp") else "udp" if protocol.startswith("udp") else protocol
    return {
        "available": True,
        "listener_protocol": normalized_protocol,
        "listener_port": port,
        "vpn_network": str(network),
        "active_clients": active_clients,
        "connected_clients": connected_clients,
        "openvpn_title": title,
        **read_server_policy_status(),
    }


def read_server_policy_status() -> dict[str, object]:
    try:
        lines = SERVER_POLICY_PATH.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        lines = []
    except (OSError, UnicodeError) as error:
        raise RequestError("No se pudo leer la política activa del laboratorio.") from error

    dns_servers: list[str] = []
    routes: list[str] = []
    full_tunnel = False
    for raw_line in lines:
        line = raw_line.strip()
        if not line.startswith('push "') or not line.endswith('"'):
            continue
        values = line[6:-1].split()
        if len(values) == 3 and values[:2] == ["dhcp-option", "DNS"]:
            try:
                address = ipaddress.ip_address(values[2])
            except ValueError as error:
                raise RequestError("La política activa contiene un DNS inválido.") from error
            if address.version != 4:
                raise RequestError("La política activa contiene un DNS no compatible.")
            dns_servers.append(str(address))
        elif len(values) == 3 and values[0] == "route":
            try:
                network = ipaddress.ip_network(f"{values[1]}/{values[2]}", strict=False)
            except ValueError as error:
                raise RequestError("La política activa contiene una ruta inválida.") from error
            if network.version != 4 or network.prefixlen == 0:
                raise RequestError("La política activa contiene una ruta no compatible.")
            routes.append(str(network))
        elif values == ["redirect-gateway", "def1"]:
            full_tunnel = True

    return {
        "pushed_dns_servers": dns_servers,
        "pushed_routes": routes,
        "internet_routing": "full_tunnel" if full_tunnel else "split",
    }


def atomic_write_file(path: Path, content: bytes, mode: int, uid: int = 0, gid: int = 65534) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    temporary_path = Path(temporary_name)
    try:
        os.fchmod(descriptor, mode)
        os.fchown(descriptor, uid, gid)
        with os.fdopen(descriptor, "wb") as output:
            descriptor = -1
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_path, path)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        temporary_path.unlink(missing_ok=True)


def build_server_policy(payload: dict[str, object]) -> tuple[bytes, list[str], list[str], str]:
    dns_servers, routes, internet_routing = validate_profile_options(payload)
    lines = ["# Gestionado por OpenVPN Manager; no editar manualmente."]
    lines.extend(f'push "dhcp-option DNS {address}"' for address in dns_servers)
    lines.extend(
        f'push "route {network.network_address} {network.netmask}"'
        for network in routes
    )
    if internet_routing == "full_tunnel":
        lines.append('push "redirect-gateway def1"')
    text = "\n".join(lines) + "\n"
    return text.encode("utf-8"), dns_servers, [str(network) for network in routes], internet_routing


def management_signal(signal_name: str) -> None:
    if signal_name not in {"SIGHUP", "SIGUSR1"}:
        raise RequestError("La señal solicitada no está permitida.")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(4)
            connection.connect(str(MANAGEMENT_SOCKET_PATH))
            with connection.makefile("r", encoding="utf-8", errors="replace") as reader:
                greeting = _read_management_line(reader)
                if not greeting.startswith(">INFO:OpenVPN Management Interface Version"):
                    raise RequestError("OpenVPN no respondió por el canal de administración esperado.")
                connection.sendall(f"signal {signal_name}\n".encode("ascii"))
                try:
                    response = _read_management_line(reader)
                except (OSError, TimeoutError, RequestError):
                    return
                if response.startswith("ERROR:"):
                    raise RequestError("OpenVPN rechazó la recarga de configuración.")
    except (OSError, TimeoutError) as error:
        raise RequestError("No se pudo ordenar la recarga al laboratorio OpenVPN.") from error


def wait_for_runtime(timeout_seconds: int) -> dict[str, object] | None:
    deadline = time.monotonic() + timeout_seconds
    stable_checks = 0
    latest: dict[str, object] | None = None
    while time.monotonic() < deadline:
        try:
            status = read_runtime_status()
            if (
                status.get("listener_protocol") in {"udp", "tcp"}
                and isinstance(status.get("listener_port"), int) and 1 <= status["listener_port"] <= 65535
                and isinstance(status.get("vpn_network"), str)
            ):
                stable_checks += 1
                latest = status
                if stable_checks >= 2:
                    return latest
            else:
                stable_checks = 0
                latest = None
        except RequestError:
            stable_checks = 0
            latest = None
        time.sleep(1)
    return None


def prune_policy_backups() -> None:
    try:
        backups = sorted(
            SERVER_POLICY_BACKUPS.glob("policy-*.conf"),
            key=lambda item: item.stat().st_mtime_ns,
            reverse=True,
        )
    except OSError:
        return
    for backup in backups[20:]:
        try:
            if stat.S_ISREG(backup.lstat().st_mode):
                backup.unlink()
        except OSError:
            pass


def apply_server_policy(payload: dict[str, object]) -> dict[str, object]:
    new_content, dns_servers, routes, internet_routing = build_server_policy(payload)
    runtime = read_runtime_status()
    if (
        runtime.get("available") is not True
        or runtime.get("listener_protocol") not in {"udp", "tcp"}
        or not isinstance(runtime.get("listener_port"), int)
        or not 1 <= runtime["listener_port"] <= 65535
        or not isinstance(runtime.get("vpn_network"), str)
    ):
        raise RequestError("OpenVPN no informa un listener y una red válidos.")
    connected = int(runtime.get("active_clients") or 0)
    if connected and payload.get("confirm_disconnect") is not True:
        raise RequestError(f"Hay {connected} clientes conectados. Confirma la interrupción para aplicar cambios.")

    try:
        info = SERVER_POLICY_PATH.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise RequestError("El archivo de política no es un archivo regular.")
        old_content = SERVER_POLICY_PATH.read_bytes()
    except FileNotFoundError:
        old_content = b"# Initial laboratory policy.\n"
    except OSError as error:
        raise RequestError("No se pudo guardar una copia de la política actual.") from error
    if old_content == new_content:
        return {"ok": True, "changed": False, "message": "La política ya estaba aplicada."}

    SERVER_POLICY_BACKUPS.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(SERVER_POLICY_BACKUPS, 0o700)
    backup_name = f"policy-{time.time_ns()}.conf"
    backup_path = SERVER_POLICY_BACKUPS / backup_name
    atomic_write_file(backup_path, old_content, 0o600, uid=0, gid=0)
    prune_policy_backups()

    try:
        atomic_write_file(SERVER_POLICY_PATH, new_content, 0o640)
        management_signal("SIGHUP")
        time.sleep(1)
        recovered = wait_for_runtime(25)
        if recovered is None:
            raise RequestError("OpenVPN no confirmó el arranque con la nueva política.")
        return {
            "ok": True,
            "changed": True,
            "message": "La política se aplicó y OpenVPN volvió a responder.",
            "backup_created": True,
            "pushed_dns_servers": dns_servers,
            "pushed_routes": routes,
            "internet_routing": internet_routing,
        }
    except Exception as error:
        try:
            atomic_write_file(SERVER_POLICY_PATH, old_content, 0o640)
            try:
                management_signal("SIGHUP")
            except RequestError:
                pass
            restored = wait_for_runtime(30)
        except Exception as rollback_error:
            raise RequestError("Falló el cambio y no se pudo completar la restauración automática; requiere revisión del laboratorio.") from rollback_error
        if restored is None:
            raise RequestError("Falló el cambio. La copia anterior se restauró, pero OpenVPN aún no ha vuelto a responder.") from error
        raise RequestError("La nueva política no inició correctamente. Se restauró la configuración anterior y OpenVPN volvió a responder.") from error


def validate_profile_options(payload: dict[str, object]) -> tuple[list[str], list[ipaddress.IPv4Network], str]:
    dns_values = payload.get("dns_servers", [])
    route_values = payload.get("routes", [])
    internet_routing = payload.get("internet_routing", "split")
    if not isinstance(dns_values, list) or len(dns_values) > 8:
        raise RequestError("La lista DNS del perfil no es válida.")
    if not isinstance(route_values, list) or len(route_values) > 32:
        raise RequestError("La lista de rutas del perfil no es válida.")
    if not isinstance(internet_routing, str) or internet_routing not in {"split", "full_tunnel"}:
        raise RequestError("El modo de salida a Internet no es válido.")
    dns_servers: list[str] = []
    for value in dns_values:
        if not isinstance(value, str):
            raise RequestError("Cada DNS debe ser una dirección IPv4.")
        try:
            address = ipaddress.ip_address(value)
        except ValueError as error:
            raise RequestError("Cada DNS debe ser una dirección IPv4 válida.") from error
        if address.version != 4:
            raise RequestError("El laboratorio actual solo admite DNS IPv4.")
        dns_servers.append(str(address))
    routes: list[ipaddress.IPv4Network] = []
    lab_network = ipaddress.ip_network(str(read_runtime_status()["vpn_network"]), strict=False)
    for value in route_values:
        if not isinstance(value, str):
            raise RequestError("Cada ruta debe ser una red IPv4 en formato CIDR.")
        try:
            network = ipaddress.ip_network(value, strict=False)
        except ValueError as error:
            raise RequestError("Cada ruta debe ser una red IPv4 en formato CIDR.") from error
        if network.version != 4 or network.prefixlen == 0:
            raise RequestError("Las rutas del laboratorio deben ser IPv4 y no pueden reemplazar la ruta predeterminada.")
        if network.overlaps(lab_network):
            raise RequestError("Una ruta no puede solaparse con la red VPN del laboratorio.")
        if network not in routes:
            routes.append(network)
    if internet_routing == "full_tunnel" and not dns_servers:
        raise RequestError("La salida de Internet por VPN requiere al menos un DNS.")
    return list(dict.fromkeys(dns_servers)), routes, internet_routing


def write_client_auth(
    common_name: str, username: str, password: str, *, overwrite: bool = False
) -> Path:
    if not username or len(username) > 64 or any(ord(char) < 32 or ord(char) == 127 for char in username):
        raise RequestError("El usuario no es válido.")
    if not 12 <= len(password) <= 128 or any(ord(char) < 32 or ord(char) == 127 for char in password):
        raise RequestError("La contraseña debe tener entre 12 y 128 caracteres y no incluir saltos de línea.")

    AUTH_PATH.mkdir(mode=0o710, parents=True, exist_ok=True)
    os.chown(AUTH_PATH, 0, 65534)
    os.chmod(AUTH_PATH, 0o710)
    record = AUTH_PATH / f"{common_name}.json"
    try:
        record_info = record.lstat()
    except FileNotFoundError:
        record_info = None
    if record_info is not None and not stat.S_ISREG(record_info.st_mode):
        raise RequestError("El archivo de credenciales del cliente no es regular.")
    if record_info is not None and not overwrite:
        raise RequestError("Ya existe una credencial para este cliente.")

    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, AUTH_HASH_ITERATIONS
    )
    content = json.dumps(
        {
            "version": 1,
            "username": username,
            "iterations": AUTH_HASH_ITERATIONS,
            "salt": salt.hex(),
            "hash": digest.hex(),
        },
        separators=(",", ":"),
    ).encode("utf-8")
    descriptor, temporary_name = tempfile.mkstemp(prefix=".auth-", dir=AUTH_PATH)
    try:
        os.fchown(descriptor, 0, 65534)
        os.fchmod(descriptor, 0o640)
        with os.fdopen(descriptor, "wb") as target:
            target.write(content)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary_name, record)
    finally:
        try:
            os.close(descriptor)
        except OSError:
            pass
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
    return record


def _atomic_write_profile(profile: Path, content: bytes, info: os.stat_result) -> None:
    descriptor, temporary_name = tempfile.mkstemp(prefix=".profile-", dir=profile.parent)
    try:
        os.fchown(descriptor, info.st_uid, info.st_gid)
        os.fchmod(descriptor, stat.S_IMODE(info.st_mode))
        with os.fdopen(descriptor, "wb") as target:
            target.write(content)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary_name, profile)
        directory_fd = os.open(profile.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        try:
            os.close(descriptor)
        except OSError:
            pass
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass


def _profile_with_auth_prompt(common_name: str) -> tuple[Path, bytes, bytes, os.stat_result]:
    profile = EXPORTS_PATH / f"{common_name}.ovpn"
    try:
        info = profile.lstat()
    except OSError as error:
        raise RequestError("No se encuentra el perfil activo del cliente.") from error
    if not stat.S_ISREG(info.st_mode):
        raise RequestError("El archivo de perfil del cliente no es regular.")
    try:
        original = profile.read_bytes()
        text = original.decode("utf-8")
    except (OSError, UnicodeError) as error:
        raise RequestError("No se pudo leer el perfil del cliente.") from error

    lines = text.splitlines(keepends=True)
    output: list[str] = []
    has_auth_prompt = False
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            words = stripped.split()
            if words[0].lower() == "auth-user-pass":
                if len(words) != 1:
                    raise RequestError("El perfil contiene una configuración auth-user-pass no compatible.")
                if has_auth_prompt:
                    continue
                has_auth_prompt = True
        output.append(line)

    updated_text = "".join(output)
    if not has_auth_prompt:
        if updated_text and not updated_text.endswith(("\n", "\r")):
            updated_text += "\n"
        updated_text += "auth-user-pass\n"
    return profile, original, updated_text.encode("utf-8"), info


def update_client_credentials(common_name: str, username: str, password: str) -> bool | None:
    profile, original_profile, updated_profile, profile_info = _profile_with_auth_prompt(common_name)
    _atomic_write_profile(profile, updated_profile, profile_info)
    try:
        write_client_auth(common_name, username, password, overwrite=True)
    except Exception as error:
        try:
            _atomic_write_profile(profile, original_profile, profile_info)
        except OSError as rollback_error:
            raise RequestError(
                "No se pudo completar el cambio y el perfil requiere revisión manual."
            ) from rollback_error
        raise error

    try:
        return disconnect_active_client(common_name)
    except RequestError:
        return None


DEFAULT_DATA_CIPHERS = ["AES-256-GCM", "AES-128-GCM", "CHACHA20-POLY1305"]
SUPPORTED_DATA_CIPHERS = set(DEFAULT_DATA_CIPHERS)

def validate_client_profile_options(payload: dict[str, object]) -> tuple[str, list[str], int, int, int]:
    tls_min_version = payload.get("tls_min_version", "1.2")
    if type(tls_min_version) is not str or tls_min_version not in {"1.2", "1.3"}:
        raise RequestError("La versión TLS mínima no es compatible.")
    data_ciphers = payload.get("data_ciphers", DEFAULT_DATA_CIPHERS)
    if (not isinstance(data_ciphers, list) or not 1 <= len(data_ciphers) <= 3
            or any(type(cipher) is not str or cipher not in SUPPORTED_DATA_CIPHERS for cipher in data_ciphers)
            or len(set(data_ciphers)) != len(data_ciphers)):
        raise RequestError("La lista de cifrados del perfil no es válida.")
    def bounded_integer(name: str, default: int, minimum: int, maximum: int) -> int:
        value = payload.get(name, default)
        if type(value) is not int or not minimum <= value <= maximum:
            raise RequestError("Un tiempo o límite de reconexión no es válido.")
        return value
    connect_timeout = bounded_integer("connect_timeout", 120, 5, 120)
    retry_interval = bounded_integer("connect_retry_interval", 5, 1, 60)
    retry_max = bounded_integer("connect_retry_max", 0, 0, 600)
    return tls_min_version, data_ciphers, connect_timeout, retry_interval, retry_max


def read_certificate_expiry(common_name: str) -> str:
    certificate_path = PKI_ISSUED_PATH / f"{common_name}.crt"
    try:
        result = subprocess.run(
            ["openssl", "x509", "-in", str(certificate_path), "-noout", "-enddate"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RequestError("No se pudo leer la caducidad del certificado emitido.") from error
    if result.returncode != 0:
        raise RequestError("No se pudo leer la caducidad del certificado emitido.")
    match = re.fullmatch(r"notAfter=(.+)", result.stdout.strip())
    if match is None:
        raise RequestError("OpenSSL devolvió una fecha de caducidad no reconocida.")
    try:
        expires_at = datetime.strptime(match.group(1), "%b %d %H:%M:%S %Y GMT").replace(tzinfo=timezone.utc)
    except ValueError as error:
        raise RequestError("OpenSSL devolvió una fecha de caducidad no válida.") from error
    return expires_at.isoformat()


def issue_profile(
    common_name: str,
    remote_host: str,
    dns_servers: list[str],
    routes: list[ipaddress.IPv4Network],
    internet_routing: str,
    auth_username: str | None = None,
    auth_password: str | None = None,
    *,
    tls_min_version: str = "1.2",
    data_ciphers: list[str] | None = None,
    connect_timeout: int = 120,
    connect_retry_interval: int = 5,
    connect_retry_max: int = 0,
    certificate_validity_mode: str = "days",
    certificate_validity_days: int = 365,
) -> str:
    profile = EXPORTS_PATH / f"{common_name}.ovpn"
    if profile.exists() or profile.is_symlink():
        raise RequestError("Ya existe un perfil para ese cliente.")
    if (auth_username is None) != (auth_password is None):
        raise RequestError("Debes proporcionar usuario y contraseña juntos.")
    env = os.environ.copy()
    runtime = read_runtime_status()
    listener_port = runtime.get("listener_port")
    listener_protocol = runtime.get("listener_protocol")
    if (
        runtime.get("available") is not True
        or type(listener_port) is not int
        or not 1 <= listener_port <= 65535
        or listener_protocol not in {"udp", "tcp"}
    ):
        raise RequestError("OpenVPN no informa un listener válido para el perfil.")
    env["OPENVPN_LAB_REMOTE_HOST"] = remote_host
    env["OPENVPN_LAB_PORT"] = str(listener_port)
    env["OPENVPN_LAB_PROTOCOL"] = str(listener_protocol)
    env["OPENVPN_LAB_DATA_CIPHERS"] = ":".join(data_ciphers or DEFAULT_DATA_CIPHERS)
    env["OPENVPN_LAB_CERT_VALIDITY_MODE"] = certificate_validity_mode
    if certificate_validity_mode == "days":
        env["OPENVPN_LAB_CERT_VALIDITY_DAYS"] = str(certificate_validity_days)
    error = run_fixed_command([CLIENT_CREATE, common_name], env)
    if error:
        raise RequestError(error)

    auth_record: Path | None = None
    try:
        info = profile.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise RequestError("El archivo de perfil generado no es regular.")
        certificate_expires_at = read_certificate_expiry(common_name)
        if auth_username is not None and auth_password is not None:
            auth_record = write_client_auth(common_name, auth_username, auth_password)

        additions: list[str] = [
            f"tls-version-min {tls_min_version}",
            f"connect-timeout {connect_timeout}",
            f"connect-retry {connect_retry_interval}",
            f"connect-retry-max {connect_retry_max}",
        ]
        if auth_username is not None:
            additions.append("auth-user-pass")
        if internet_routing == "full_tunnel":
            additions.append("redirect-gateway def1")
        additions.extend(
            f"route {network.network_address} {network.netmask}" for network in routes
        )
        additions.extend(f"dhcp-option DNS {address}" for address in dns_servers)
        if additions:
            with profile.open("a", encoding="utf-8") as profile_file:
                profile_file.write("\n# Opciones seleccionadas en OpenVPN Manager\n")
                profile_file.write("\n".join(additions) + "\n")
        os.chmod(profile, 0o600)
        uid = int(os.getenv("OPENVPN_LAB_HOST_UID", "1000"))
        gid = int(os.getenv("OPENVPN_LAB_HOST_GID", "1000"))
        os.chown(profile, uid, gid)
        return certificate_expires_at
    except Exception as error:
        profile.unlink(missing_ok=True)
        if auth_record is not None:
            auth_record.unlink(missing_ok=True)
        cleanup_error = run_fixed_command([CLIENT_REVOKE, common_name], os.environ.copy())
        if cleanup_error:
            raise RequestError(
                "No se pudo completar el perfil y el certificado requiere revisión del laboratorio."
            ) from error
        if isinstance(error, RequestError):
            raise error
        raise RequestError("No se pudo preparar el perfil de laboratorio.") from error


def refresh_profile(
    common_name: str,
    remote_host: str,
    tls_min_version: str = "1.2",
    data_ciphers: list[str] | None = None,
    connect_timeout: int = 120,
    connect_retry_interval: int = 5,
    connect_retry_max: int = 0,
) -> bool:
    remote_host = validate_remote_host(remote_host)
    runtime = read_runtime_status()
    listener_port = runtime.get("listener_port")
    listener_protocol = runtime.get("listener_protocol")
    if (
        runtime.get("available") is not True
        or type(listener_port) is not int
        or not 1 <= listener_port <= 65535
        or listener_protocol not in {"udp", "tcp"}
    ):
        raise RequestError("OpenVPN no informa un listener válido para el perfil.")
    client_protocol = "tcp-client" if listener_protocol == "tcp" else "udp"

    dns_servers, routes, internet_routing = validate_profile_options(
        {
            "dns_servers": runtime.get("pushed_dns_servers", []),
            "routes": runtime.get("pushed_routes", []),
            "internet_routing": runtime.get("internet_routing", "split"),
        }
    )
    profile = EXPORTS_PATH / f"{common_name}.ovpn"
    try:
        info = profile.lstat()
    except OSError as error:
        raise RequestError("No se encuentra el perfil activo del cliente.") from error
    if not stat.S_ISREG(info.st_mode):
        raise RequestError("El archivo de perfil del cliente no es regular.")
    if info.st_size > 1024 * 1024:
        raise RequestError("El perfil del cliente supera el tamaño permitido.")
    try:
        original = profile.read_bytes()
        text = original.decode("utf-8")
    except (OSError, UnicodeError) as error:
        raise RequestError("No se pudo leer el perfil del cliente.") from error

    marker = "# Opciones seleccionadas en OpenVPN Manager"
    output: list[str] = []
    inline_block: str | None = None
    remote_count = 0
    protocol_count = 0
    use_password_auth = False
    for line in text.splitlines():
        stripped = line.strip()
        opening = re.fullmatch(r"<([A-Za-z0-9_-]+)>", stripped)
        closing = re.fullmatch(r"</([A-Za-z0-9_-]+)>", stripped)
        if inline_block is not None:
            if opening:
                raise RequestError("El perfil contiene bloques en línea anidados.")
            if closing:
                if closing.group(1).lower() != inline_block:
                    raise RequestError("El perfil contiene un bloque en línea incompleto.")
                inline_block = None
            output.append(line)
            continue
        if closing:
            raise RequestError("El perfil contiene un bloque en línea incompleto.")
        if opening:
            inline_block = opening.group(1).lower()
            output.append(line)
            continue
        if stripped.startswith("<") or stripped.startswith("</"):
            raise RequestError("El perfil contiene un marcador en línea no válido.")
        if stripped == marker:
            continue
        if stripped and not stripped.startswith(("#", ";")):
            words = stripped.split()
            directive = words[0].lower()
            if directive == "remote":
                remote_count += 1
                if remote_count == 1:
                    output.append(f"remote {remote_host} {listener_port}")
                continue
            if directive == "proto":
                protocol_count += 1
                if protocol_count == 1:
                    output.append(f"proto {client_protocol}")
                continue
            if directive == "auth-user-pass":
                if len(words) != 1:
                    raise RequestError("El perfil contiene una autenticación de usuario no compatible.")
                use_password_auth = True
                continue
            if directive in {"redirect-gateway", "route"}:
                continue
            if directive == "dhcp-option" and len(words) >= 2 and words[1].lower() == "dns":
                continue
        output.append(line)

    if inline_block is not None:
        raise RequestError("El perfil contiene un bloque en línea incompleto.")
    if remote_count != 1 or protocol_count != 1:
        raise RequestError("El perfil no contiene un único destino y protocolo compatibles.")

    managed_options: list[str] = []
    if use_password_auth:
        managed_options.append("auth-user-pass")
    if internet_routing == "full_tunnel":
        managed_options.append("redirect-gateway def1")
    managed_options.extend(
        f"route {network.network_address} {network.netmask}" for network in routes
    )
    managed_options.extend(f"dhcp-option DNS {address}" for address in dns_servers)
    while output and not output[-1].strip():
        output.pop()
    output.extend(["", marker, *managed_options])
    updated = ("\n".join(output) + "\n").encode("utf-8")
    if len(updated) > 1024 * 1024:
        raise RequestError("El perfil actualizado supera el tamaño permitido.")
    changed = updated != original
    if changed:
        _atomic_write_profile(profile, updated, info)
    return changed


def revoke_profile(common_name: str) -> None:
    env = os.environ.copy()
    error = run_fixed_command([CLIENT_REVOKE, common_name], env)
    if error:
        raise RequestError(error)
    session_error: RequestError | None = None
    try:
        disconnect_active_client(common_name)
    except RequestError as error:
        session_error = error
    profile = EXPORTS_PATH / f"{common_name}.ovpn"
    try:
        profile.unlink(missing_ok=True)
    except OSError as error:
        raise RequestError("El certificado se revocó, pero no se pudo retirar el perfil descargable.") from error
    if session_error is not None:
        raise RequestError(
            "El certificado se revocó y el perfil se retiró, pero no se pudo confirmar la desconexión de la sesión activa."
        ) from session_error


def execute_request(payload: object) -> dict[str, object]:
    if not isinstance(payload, dict):
        raise RequestError("La solicitud no tiene el formato esperado.")
    operation = payload.get("operation")
    if operation == "status":
        return {"ok": True, **read_runtime_status()}
    if operation == "health":
        return {"ok": True, "available": True}
    if operation == "apply_policy":
        return apply_server_policy(payload)
    common_name = validate_common_name(payload.get("common_name"))
    if operation == "issue":
        remote_host = validate_remote_host(payload.get("remote_host"))
        dns_servers, routes, internet_routing = validate_profile_options(payload)
        tls_min_version, data_ciphers, connect_timeout, retry_interval, retry_max = validate_client_profile_options(payload)
        auth_username = payload.get("auth_username")
        auth_password = payload.get("auth_password")
        if auth_username is not None and not isinstance(auth_username, str):
            raise RequestError("El usuario no es válido.")
        if auth_password is not None and not isinstance(auth_password, str):
            raise RequestError("La contraseña no es válida.")
        validity_mode = payload.get("certificate_validity_mode", "days")
        validity_days = payload.get("certificate_validity_days", 365)
        if validity_mode not in {"days", "indefinite"}:
            raise RequestError("La caducidad del certificado no es válida.")
        if validity_mode == "days" and (type(validity_days) is not int or not 1 <= validity_days <= 36500):
            raise RequestError("La duración debe estar entre 1 y 36.500 días.")
        certificate_expires_at = issue_profile(
            common_name,
            remote_host,
            dns_servers,
            routes,
            internet_routing,
            auth_username=auth_username,
            auth_password=auth_password,
            tls_min_version=tls_min_version,
            data_ciphers=data_ciphers,
            connect_timeout=connect_timeout,
            connect_retry_interval=retry_interval,
            connect_retry_max=retry_max,
            certificate_validity_mode=validity_mode,
            certificate_validity_days=validity_days if validity_mode == "days" else 365,
        )
        return {
            "ok": True,
            "message": "Certificado y perfil emitidos.",
            "certificate_expires_at": certificate_expires_at,
        }
    if operation == "refresh_profile":
        remote_host = validate_remote_host(payload.get("remote_host"))
        tls_min_version, data_ciphers, connect_timeout, retry_interval, retry_max = validate_client_profile_options(payload)
        changed = refresh_profile(
            common_name,
            remote_host,
            tls_min_version=tls_min_version,
            data_ciphers=data_ciphers,
            connect_timeout=connect_timeout,
            connect_retry_interval=retry_interval,
            connect_retry_max=retry_max,
        )
        return {
            "ok": True,
            "changed": changed,
            "message": "El perfil refleja el listener y la política activos.",
        }
    if operation == "set_auth":
        auth_username = payload.get("auth_username")
        auth_password = payload.get("auth_password")
        if not isinstance(auth_username, str) or not isinstance(auth_password, str):
            raise RequestError("Debes proporcionar un usuario y una contraseña válidos.")
        session_terminated = update_client_credentials(common_name, auth_username, auth_password)
        return {
            "ok": True,
            "message": "Credenciales actualizadas.",
            "session_terminated": session_terminated,
        }
    if operation == "revoke":
        revoke_profile(common_name)
        return {"ok": True, "message": "Certificado revocado; se cerró la sesión activa si existía y se retiró el perfil descargable."}
    raise RequestError("Operación de laboratorio no permitida.")


class ControlRequestHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        self.request.settimeout(OPERATION_TIMEOUT_SECONDS + 10)
        raw = self.rfile.readline(MAX_REQUEST_BYTES + 1)
        if not raw or len(raw) > MAX_REQUEST_BYTES or not raw.endswith(b"\n"):
            self.write_response({"ok": False, "message": "Solicitud demasiado grande o incompleta."})
            return
        try:
            payload = json.loads(raw.decode("utf-8"))
            if isinstance(payload, dict) and payload.get("operation") == "health":
                response = {"ok": True, "available": True}
            else:
                with OPERATION_LOCK:
                    response = execute_request(payload)
        except (UnicodeDecodeError, json.JSONDecodeError):
            response = {"ok": False, "message": "La solicitud no es JSON válido."}
        except (RequestError, ValueError, OSError) as error:
            response = {"ok": False, "message": str(error)[:300]}
        except Exception:
            response = {"ok": False, "message": "Error interno del control de laboratorio."}
        self.write_response(response)

    def write_response(self, response: dict[str, object]) -> None:
        encoded = json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > MAX_RESPONSE_BYTES:
            encoded = b'{"ok":false,"message":"Respuesta del laboratorio demasiado grande."}'
        self.wfile.write(encoded + b"\n")


def remove_stale_socket() -> None:
    try:
        info = SOCKET_PATH.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISSOCK(info.st_mode):
        raise RuntimeError("La ruta del control existe y no es un socket.")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.25)
        try:
            probe.connect(str(SOCKET_PATH))
        except OSError:
            SOCKET_PATH.unlink()
            return
    raise RuntimeError("Ya hay un control de laboratorio activo en esta ruta.")


def main() -> None:
    EXPORTS_PATH.mkdir(parents=True, exist_ok=True)
    remove_stale_socket()
    server = socketserver.ThreadingUnixStreamServer(str(SOCKET_PATH), ControlRequestHandler)
    server.daemon_threads = True
    uid = int(os.getenv("OPENVPN_LAB_HOST_UID", "1000"))
    gid = int(os.getenv("OPENVPN_LAB_HOST_GID", "1000"))
    os.chmod(SOCKET_PATH, 0o660)
    os.chown(SOCKET_PATH, uid, gid)
    print("Control aislado de laboratorio listo en /exports/control.sock", flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        try:
            SOCKET_PATH.unlink()
        except FileNotFoundError:
            pass


if __name__ == "__main__":
    main()
