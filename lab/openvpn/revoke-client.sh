#!/bin/sh
set -e
name=$1
case "$name" in
    ""|[!A-Za-z0-9]*|*[!A-Za-z0-9_-]*)
        echo "Nombre inválido." >&2
        exit 2
        ;;
esac
if [ "$(printf '%s' "$name" | wc -c)" -gt 48 ]; then
    echo "Nombre inválido." >&2
    exit 2
fi

pki=/var/lib/openvpn/pki
if [ ! -s "$pki/issued/$name.crt" ]; then
    echo "No existe certificado para $name." >&2
    exit 3
fi
EASYRSA_BIN=$(command -v easyrsa || true)
if [ -z "$EASYRSA_BIN" ]; then
    EASYRSA_BIN=/usr/share/easy-rsa/easyrsa
fi
export EASYRSA_PKI="$pki"
export EASYRSA_BATCH=1
if ! grep -F "/CN=$name" "$pki/index.txt" | grep -q '^R'; then
    "$EASYRSA_BIN" revoke "$name"
fi
"$EASYRSA_BIN" gen-crl
chgrp nogroup "$pki/crl.pem"
chmod 0640 "$pki/crl.pem"
rm -f -- "$pki/client-auth/$name.json"
printf 'Certificado de laboratorio revocado: %s\n' "$name"
