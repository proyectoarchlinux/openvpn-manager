from __future__ import annotations

import fcntl
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

REQUEST_DIR = Path("/run/openvpn-manager")
REQUEST_PATH = REQUEST_DIR / "lab-reconfigure.json"
LOCK_PATH = REQUEST_DIR / "lab-reconfigure.lock"
COMMAND = ["/usr/bin/sudo", "-n", "/usr/bin/systemctl", "start", "openvpn-manager-lab-reconfigure.service"]


class LabListenerUnavailable(RuntimeError):
    pass


def _unlink_quietly(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def reconfigure_lab_listener(target: dict[str, Any], rollback: dict[str, Any]) -> None:
    """Ask the allow-listed host unit to recreate only the isolated lab listener."""
    if not REQUEST_DIR.is_dir():
        raise LabListenerUnavailable("La integración segura de cambios de listener no está instalada.")

    try:
        lock_fd = os.open(LOCK_PATH, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except OSError as error:
        raise LabListenerUnavailable("No se puede abrir el canal seguro de reconfiguración.") from error

    temporary_fd = -1
    temporary_path: Path | None = None
    request_installed = False
    try:
        with os.fdopen(lock_fd, "a+", encoding="utf-8") as lock_file:
            lock_fd = -1
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                temporary_fd, temporary_name = tempfile.mkstemp(prefix=".lab-reconfigure-", dir=REQUEST_DIR)
                temporary_path = Path(temporary_name)
                os.fchmod(temporary_fd, 0o600)
                with os.fdopen(temporary_fd, "w", encoding="utf-8") as request_file:
                    temporary_fd = -1
                    json.dump(
                        {"target": target, "rollback": rollback},
                        request_file,
                        ensure_ascii=True,
                        allow_nan=False,
                        separators=(",", ":"),
                    )
                    request_file.flush()
                    os.fsync(request_file.fileno())
                os.replace(temporary_path, REQUEST_PATH)
                request_installed = True

                try:
                    result = subprocess.run(
                        COMMAND,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                        timeout=120,
                        env={"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin", "HOME": "/home/daniel"},
                    )
                except (OSError, subprocess.SubprocessError) as error:
                    raise LabListenerUnavailable("No se pudo solicitar la reconfiguración del laboratorio.") from error
                if result.returncode != 0:
                    raise LabListenerUnavailable(
                        "La reconfiguración del listener falló. El servicio intentó conservar o restaurar la configuración anterior."
                    )
            except LabListenerUnavailable:
                raise
            except (OSError, TypeError, ValueError) as error:
                raise LabListenerUnavailable("No se pudo preparar la solicitud segura de reconfiguración.") from error
            finally:
                if temporary_fd >= 0:
                    os.close(temporary_fd)
                if temporary_path is not None:
                    _unlink_quietly(temporary_path)
                if request_installed:
                    _unlink_quietly(REQUEST_PATH)
    except LabListenerUnavailable:
        raise
    except (OSError, subprocess.SubprocessError) as error:
        raise LabListenerUnavailable("No se pudo bloquear el canal de reconfiguración del laboratorio.") from error
    finally:
        if lock_fd >= 0:
            os.close(lock_fd)
