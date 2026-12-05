#!/bin/sh
set -eu
umask 077

pki=/var/lib/openvpn/pki
mkdir -p "$pki" "$pki/client-auth" /exports /tmp
policy_file="$pki/manager-policy.conf"
if [ ! -e "$policy_file" ]; then
    printf '%s\n' '# Política inicial del laboratorio.' > "$policy_file"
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
iptables -t nat -C POSTROUTING -s 10.77.0.0/24 -o eth0 -j MASQUERADE 2>/dev/null || iptables -t nat -A POSTROUTING -s 10.77.0.0/24 -o eth0 -j MASQUERADE

exec openvpn --config /etc/openvpn/server.conf
