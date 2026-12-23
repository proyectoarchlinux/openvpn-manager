from __future__ import annotations

import ipaddress
import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator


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
