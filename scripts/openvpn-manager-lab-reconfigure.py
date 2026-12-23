#!/usr/bin/python3
"""Root-owned, allow-listed Docker Compose reconfiguration for the lab VPN only."""
from __future__ import annotations

import ipaddress
import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REQUEST = Path("/run/openvpn-manager/lab-reconfigure.json")
ENV_FILE = Path("/etc/openvpn-manager/lab.env")
COMPOSE_FILE = Path("/etc/openvpn-manager/lab-compose.yaml")
PROJECT_DIR = Path("/var/lib/openvpn-manager/lab")
CONTAINER = "openvpn-manager-lab"
DOCKER = "/usr/bin/docker"
RFC1918 = tuple(ipaddress.ip_network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


class ApplyError(Exception):
    pass


def require_root_owned(path: Path) -> None:
    try:
        info = path.stat()
    except OSError as error:
        raise ApplyError("Falta un archivo root-owned requerido por el reconfigurador.") from error
    if info.st_uid != 0 or stat.S_IMODE(info.st_mode) & 0o022:
        raise ApplyError("La configuración privilegiada no tiene propietario y permisos seguros.")


def validate_listener(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or set(value) != {"port", "protocol", "vpn_network"}:
        raise ApplyError("La solicitud de listener no tiene el formato esperado.")
    port, protocol = value["port"], value["protocol"]
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ApplyError("El puerto debe estar entre 1 y 65535.")
    if protocol not in {"udp", "tcp"}:
        raise ApplyError("El protocolo solo puede ser UDP o TCP.")
    try:
        network = ipaddress.ip_network(str(value["vpn_network"]), strict=False)
    except ValueError as error:
        raise ApplyError("La red VPN no es válida.") from error
    if network.version != 4 or not 16 <= network.prefixlen <= 29:
        raise ApplyError("La red VPN debe ser IPv4 privada entre /16 y /29.")
    if not any(network.subnet_of(private) for private in RFC1918):
        raise ApplyError("La red VPN debe pertenecer a un rango privado RFC1918.")
    return {"port": port, "protocol": protocol, "vpn_network": network.with_prefixlen}


def read_request(runtime_uid: int) -> tuple[dict[str, object], dict[str, object]]:
    try:
        request_uid = runtime_uid
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(REQUEST, flags)
    except (OSError, KeyError) as error:
        raise ApplyError("No se pudo leer la solicitud de reconfiguración.") from error
    with os.fdopen(fd, "rb") as request_file:
        info = os.fstat(request_file.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != request_uid
            or stat.S_IMODE(info.st_mode) != 0o600
        ):
            raise ApplyError("El archivo de solicitud no es seguro.")
        raw = request_file.read(8193)
    if len(raw) > 8192:
        raise ApplyError("La solicitud es demasiado grande.")
    try:
        request = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ApplyError("La solicitud no contiene JSON válido.") from error
    if not isinstance(request, dict) or set(request) != {"target", "rollback"}:
        raise ApplyError("La solicitud no tiene el formato esperado para aplicar y restaurar.")
    return validate_listener(request["target"]), validate_listener(request["rollback"])

def read_env_file() -> dict[str, str]:
    require_root_owned(ENV_FILE)
    values: dict[str, str] = {}
    allowed = {"OPENVPN_MANAGER_RUNTIME_UID", "OPENVPN_LAB_BIND_ADDRESS", "OPENVPN_LAB_REMOTE_HOST", "OPENVPN_LAB_HOST_UID", "OPENVPN_LAB_HOST_GID", "OPENVPN_LAB_EXPORTS_DIR", "OPENVPN_LAB_PORT", "OPENVPN_LAB_PROTOCOL", "OPENVPN_LAB_NETWORK"}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or key not in allowed or key in values or not value or any(char.isspace() for char in value):
            raise ApplyError("El archivo protegido del laboratorio contiene una entrada no permitida.")
        values[key] = value
    try:
        bind_address = ipaddress.ip_address(values["OPENVPN_LAB_BIND_ADDRESS"])
        remote_host = values["OPENVPN_LAB_REMOTE_HOST"]
        if bind_address.version != 4 or not remote_host or len(remote_host) > 253:
            raise ValueError
        for key in ("OPENVPN_LAB_HOST_UID", "OPENVPN_LAB_HOST_GID", "OPENVPN_MANAGER_RUNTIME_UID", "OPENVPN_LAB_PORT"):
            if key not in values or not values[key].isdigit():
                raise ValueError
        if int(values["OPENVPN_MANAGER_RUNTIME_UID"]) <= 0 or not 1 <= int(values["OPENVPN_LAB_PORT"]) <= 65535:
            raise ValueError
        if values.get("OPENVPN_LAB_PROTOCOL") not in {"udp", "tcp"}:
            raise ValueError
        initial = validate_listener({"port": int(values["OPENVPN_LAB_PORT"]), "protocol": values["OPENVPN_LAB_PROTOCOL"], "vpn_network": values["OPENVPN_LAB_NETWORK"]})
        values["OPENVPN_LAB_NETWORK"] = str(initial["vpn_network"])
        exports_dir = Path(values["OPENVPN_LAB_EXPORTS_DIR"])
        if not exports_dir.is_absolute() or exports_dir.resolve(strict=True) != exports_dir:
            raise ValueError
        export_info = exports_dir.stat()
        if not stat.S_ISDIR(export_info.st_mode) or export_info.st_uid != 0 or stat.S_IMODE(export_info.st_mode) & 0o002:
            raise ValueError
        parent = exports_dir.parent
        while parent != Path("/"):
            parent_info = parent.stat()
            if parent_info.st_uid != 0 or stat.S_IMODE(parent_info.st_mode) & 0o022:
                raise ValueError
            parent = parent.parent
    except (KeyError, ValueError) as error:
        raise ApplyError("La dirección de escucha o el destino del laboratorio no son válidos.") from error
    return values


def run_compose(target: dict[str, object], exports_dir: str) -> None:
    environment = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin",
        "HOME": "/root",
        "OPENVPN_LAB_PORT": str(target["port"]),
        "OPENVPN_LAB_PROTOCOL": str(target["protocol"]),
        "OPENVPN_LAB_NETWORK": str(target["vpn_network"]),
        "OPENVPN_LAB_EXPORTS_DIR": exports_dir,
    }
    command = [
        DOCKER, "compose", "--project-name", "openvpn",
        "--project-directory", str(PROJECT_DIR), "--env-file", str(ENV_FILE),
        "--file", str(COMPOSE_FILE), "--profile", "lab", "up", "--detach",
        "--no-deps", "--force-recreate", "--no-build", "openvpn-lab",
    ]
    result = subprocess.run(command, cwd=PROJECT_DIR, env=environment, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90, check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        if detail:
            print(f"Docker Compose reconfiguration failed: {detail[-1200:]}", file=sys.stderr)
        raise ApplyError("Docker Compose no pudo recrear el servicio aislado del laboratorio.")


def wait_healthy(expected: dict[str, object], bind_address: str) -> None:
    deadline = time.monotonic() + 60
    inspect_health = [DOCKER, "inspect", "--format", "{{json .State.Health.Status}}", CONTAINER]
    while time.monotonic() < deadline:
        result = subprocess.run(inspect_health, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, check=False)
        if result.returncode == 0 and result.stdout.strip().strip('"') == "healthy":
            result = subprocess.run(
                [DOCKER, "inspect", "--format", "{{json .NetworkSettings.Ports}}", CONTAINER],
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, check=False,
            )
            try:
                published = json.loads(result.stdout)
                key = str(expected["port"]) + "/" + str(expected["protocol"])
                mappings = published.get(key) or []
                if mappings and any(item.get("HostPort") == str(expected["port"]) and item.get("HostIp") == bind_address for item in mappings):
                    return
            except (json.JSONDecodeError, AttributeError):
                pass
        time.sleep(2)
    raise ApplyError("El laboratorio no quedó saludable con el nuevo listener.")


def check_conflicts(target: dict[str, object], previous: dict[str, object], bind_address: str) -> None:
    if target["vpn_network"] != previous["vpn_network"]:
        result = subprocess.run(["/usr/sbin/ip", "-j", "route", "show", "table", "main"], capture_output=True, text=True, timeout=5, check=False)
        if result.returncode != 0:
            raise ApplyError("No se pudo comprobar si la red VPN se solapa con rutas del host.")
        try:
            routes = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise ApplyError("No se pudo interpretar la tabla de rutas del host.") from error
        network = ipaddress.ip_network(str(target["vpn_network"]))
        for route in routes:
            destination = route.get("dst")
            if not destination or destination == "default":
                continue
            try:
                host_network = ipaddress.ip_network(destination, strict=False)
            except ValueError:
                continue
            if host_network.version == 4 and network.overlaps(host_network):
                raise ApplyError("La red VPN se solapa con una ruta existente del host.")

    changed = (target["port"], target["protocol"]) != (previous["port"], previous["protocol"])
    if changed:
        family = socket.SOCK_DGRAM if target["protocol"] == "udp" else socket.SOCK_STREAM
        try:
            with socket.socket(socket.AF_INET, family) as probe:
                probe.bind((bind_address, int(target["port"])))
        except OSError as error:
            raise ApplyError("El puerto elegido ya está ocupado en la dirección de escucha.") from error


def persist_listener_environment(target: dict[str, object]) -> None:
    updates = {
        "OPENVPN_LAB_PORT": str(target["port"]),
        "OPENVPN_LAB_PROTOCOL": str(target["protocol"]),
        "OPENVPN_LAB_NETWORK": str(target["vpn_network"]),
    }
    try:
        original = ENV_FILE.read_text(encoding="utf-8").splitlines()
        output: list[str] = []
        seen: set[str] = set()
        for line in original:
            key, separator, _ = line.partition("=")
            if separator and key in updates:
                if key in seen:
                    raise ApplyError("El archivo protegido repite un valor del listener.")
                output.append(f"{key}={updates[key]}")
                seen.add(key)
            else:
                output.append(line)
        for key, value in updates.items():
            if key not in seen:
                output.append(f"{key}={value}")
        descriptor, temporary_name = tempfile.mkstemp(prefix=".lab.env.", dir=str(ENV_FILE.parent))
        try:
            os.fchown(descriptor, 0, 0)
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                descriptor = -1
                stream.write("\n".join(output) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_name, ENV_FILE)
            directory_fd = os.open(ENV_FILE.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass
    except ApplyError:
        raise
    except OSError as error:
        raise ApplyError("No se pudo guardar el listener para el proximo arranque.") from error

def apply(target: dict[str, object], bind_address: str, exports_dir: str) -> None:
    run_compose(target, exports_dir)
    wait_healthy(target, bind_address)
    persist_listener_environment(target)


def main() -> int:
    try:
        env_values = read_env_file()
        require_root_owned(COMPOSE_FILE)
        require_root_owned(PROJECT_DIR)
        target, rollback = read_request(int(env_values["OPENVPN_MANAGER_RUNTIME_UID"]))
        bind_address = env_values["OPENVPN_LAB_BIND_ADDRESS"]
        check_conflicts(target, rollback, bind_address)
        try:
            apply(target, bind_address, env_values["OPENVPN_LAB_EXPORTS_DIR"])
        except (ApplyError, OSError, subprocess.SubprocessError) as error:
            print(f"Target listener apply failed: {error}", file=sys.stderr)
            try:
                apply(rollback, bind_address, env_values["OPENVPN_LAB_EXPORTS_DIR"])
            except (ApplyError, OSError, subprocess.SubprocessError) as rollback_error:
                print(f"Listener rollback failed: {rollback_error}", file=sys.stderr)
                raise ApplyError("Falló el cambio y también su restauración automática; el listener requiere revisión local.") from error
            raise ApplyError("Falló el cambio; el listener anterior quedó restaurado.") from error
        return 0
    except (ApplyError, OSError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
