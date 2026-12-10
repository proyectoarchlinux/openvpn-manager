#!/bin/sh
set -eu
umask 077

set -- $(python3 - <<'PY'
import ipaddress
import os
import re
from pathlib import Path

port = os.environ.get("OPENVPN_LAB_PORT", "1195")
protocol = os.environ.get("OPENVPN_LAB_PROTOCOL", "udp").lower()
network_value = os.environ.get("OPENVPN_LAB_NETWORK", "$VPN_NETWORK_CIDR")
if not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
    raise SystemExit("Puerto de OpenVPN inválido.")
if protocol not in {"udp", "tcp"}:
    raise SystemExit("Protocolo de OpenVPN inválido.")
try:
    network = ipaddress.ip_network(network_value, strict=False)
except ValueError as error:
    raise SystemExit("Red VPN inválida.") from error
private = tuple(ipaddress.ip_network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
if network.version != 4 or not 16 <= network.prefixlen <= 29 or not any(network.subnet_of(value) for value in private):
    raise SystemExit("La red VPN debe ser IPv4 privada entre /16 y /29.")
template_path = Path("/etc/openvpn/server.conf.template")
config_path = Path("/exports/server.conf")
config = template_path.read_text(encoding="utf-8")
for marker, replacement in {
    "@OPENVPN_LAB_PORT@": port,
    "@OPENVPN_LAB_PROTOCOL@": protocol,
    "@VPN_NETWORK_ADDRESS@": str(network.network_address),
    "@VPN_NETWORK_NETMASK@": str(network.netmask),
}.items():
    config = config.replace(marker, replacement)
config_path.write_text(config, encoding="utf-8")
config_path.chmod(0o644)
print(network.with_prefixlen, network.network_address, network.netmask)
PY
)
VPN_NETWORK_CIDR=$1
VPN_NETWORK_ADDRESS=$2
VPN_NETWORK_NETMASK=$3
export OPENVPN_LAB_PORT OPENVPN_LAB_PROTOCOL OPENVPN_LAB_NETWORK

pki=/var/lib/openvpn/pki
mkdir -p "$pki" "$pki/client-auth" /exports /tmp
policy_file=/var/lib/openvpn/manager-policy.conf
if [ ! -e "$policy_file" ]; then
    PYTHONPATH=/usr/local/lib/openvpn-manager python3 - <<'PY_POLICY'
import os
from pathlib import Path
from control_service import build_server_policy

payload = {
    "dns_servers": [value.strip() for value in os.getenv("OPENVPN_MANAGER_INITIAL_DNS_SERVERS", "").split(",") if value.strip()],
    "routes": [value.strip() for value in os.getenv("OPENVPN_MANAGER_INITIAL_ROUTES", "").split(",") if value.strip()],
    "internet_routing": os.getenv("OPENVPN_MANAGER_INITIAL_INTERNET_ROUTING", "split"),
}
content, _, _, _ = build_server_policy(payload)
Path("/var/lib/openvpn/manager-policy.conf").write_bytes(content)
PY_POLICY
fi
chgrp nogroup "$policy_file"
chmod 0640 "$policy_file"
# The auth verifier runs as nobody:nogroup; expose only traversal and read access.
chgrp nogroup "$pki/client-auth"
chmod 0710 "$pki/client-auth"
# OpenVPN drops to nobody:nogroup and rereads the CRL for new TLS handshakes.
# Allow path traversal for that group without exposing directory listings.
chgrp nogroup /var/lib/openvpn "$pki"
chmod 0710 /var/lib/openvpn "$pki"

EASYRSA_BIN=$(command -v easyrsa || true)
if [ -z "$EASYRSA_BIN" ]; then
    EASYRSA_BIN=/usr/share/easy-rsa/easyrsa
fi
if [ ! -x "$EASYRSA_BIN" ]; then
    echo "Easy-RSA no está instalado en la imagen de laboratorio." >&2
    exit 1
fi

export EASYRSA_PKI="$pki"
export EASYRSA_BATCH=1
export EASYRSA_REQ_CN=OpenVPN-Manager-Lab
export EASYRSA_CRL_DAYS=3650

if [ ! -s "$pki/ca.crt" ]; then
    "$EASYRSA_BIN" init-pki
    "$EASYRSA_BIN" build-ca nopass
fi
if [ ! -s "$pki/issued/server.crt" ]; then
    "$EASYRSA_BIN" build-server-full server nopass
fi
if [ ! -s "$pki/crl.pem" ]; then
    "$EASYRSA_BIN" gen-crl
fi
if [ ! -s "$pki/tls-crypt.key" ]; then
    openvpn --genkey secret "$pki/tls-crypt.key"
fi
chgrp nogroup "$pki/crl.pem" "$pki/issued" "$pki/private"
chmod 0640 "$pki/crl.pem"
chmod 0710 "$pki/issued" "$pki/private"
for key_file in "$pki/ca.crt" "$pki/issued/server.crt" "$pki/private/server.key" "$pki/tls-crypt.key"; do
    chgrp nogroup "$key_file"
    chmod 0640 "$key_file"
done

iptables -C FORWARD -i tun0 -o eth0 -j ACCEPT 2>/dev/null || iptables -A FORWARD -i tun0 -o eth0 -j ACCEPT
iptables -C FORWARD -i eth0 -o tun0 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT 2>/dev/null || iptables -A FORWARD -i eth0 -o tun0 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
iptables -t nat -C POSTROUTING -s $VPN_NETWORK_CIDR -o eth0 -j MASQUERADE 2>/dev/null || iptables -t nat -A POSTROUTING -s $VPN_NETWORK_CIDR -o eth0 -j MASQUERADE

exec openvpn --config /exports/server.conf
