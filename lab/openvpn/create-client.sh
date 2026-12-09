#!/bin/sh
set -e
umask 077
name=$1

case "$name" in
    ""|[!A-Za-z0-9]*|*[!A-Za-z0-9_-]*)
        echo "Nombre inválido. Usa letras, números, guion o guion bajo; empieza por letra o número." >&2
        exit 2
        ;;
esac
if [ "$(printf '%s' "$name" | wc -c)" -gt 48 ]; then
    echo "El nombre no puede superar 48 caracteres." >&2
    exit 2
fi

if [ -z "$OPENVPN_LAB_REMOTE_HOST" ]; then
    echo "Falta OPENVPN_LAB_REMOTE_HOST en el entorno del laboratorio." >&2
    exit 4
fi
case "$OPENVPN_LAB_REMOTE_HOST" in
    *[!A-Za-z0-9.-]*)
        echo "OPENVPN_LAB_REMOTE_HOST debe ser un nombre DNS o IPv4." >&2
        exit 4
        ;;
esac
case "${OPENVPN_LAB_PROTOCOL:-}" in
    udp) profile_protocol=udp ;;
    tcp) profile_protocol=tcp-client ;;
    *)
        echo "OPENVPN_LAB_PROTOCOL debe ser udp o tcp." >&2
        exit 4
        ;;
esac
case "${OPENVPN_LAB_PORT:-}" in
    ''|*[!0-9]*)
        echo "OPENVPN_LAB_PORT debe ser un puerto numérico." >&2
        exit 4
        ;;
esac
if [ "$OPENVPN_LAB_PORT" -lt 1 ] || [ "$OPENVPN_LAB_PORT" -gt 65535 ]; then
    echo "OPENVPN_LAB_PORT debe estar entre 1 y 65535." >&2
    exit 4
fi

pki=/var/lib/openvpn/pki
EASYRSA_BIN=$(command -v easyrsa || true)
if [ -z "$EASYRSA_BIN" ]; then
    EASYRSA_BIN=/usr/share/easy-rsa/easyrsa
fi
export EASYRSA_PKI="$pki"
export EASYRSA_BATCH=1
export EASYRSA_REQ_CN="$name"

validity_mode=${OPENVPN_LAB_CERT_VALIDITY_MODE:-days}
validity_days=${OPENVPN_LAB_CERT_VALIDITY_DAYS:-365}
case "$validity_mode" in
    days)
        case "$validity_days" in
            ''|*[!0-9]*) echo "La duración del certificado debe ser un número de días." >&2; exit 4 ;;
        esac
        if [ "$validity_days" -lt 1 ] || [ "$validity_days" -gt 36500 ]; then
            echo "La duración debe estar entre 1 y 36.500 días." >&2
            exit 4
        fi
        ;;
    indefinite) ;;
    *) echo "La caducidad del certificado no es válida." >&2; exit 4 ;;
esac

ca_end_date=$(openssl x509 -in "$pki/ca.crt" -noout -enddate | sed 's/^notAfter=//')
ca_end_epoch=$(date -u -d "$ca_end_date" +%s) || {
    echo "No se pudo calcular la caducidad de la autoridad certificadora." >&2
    exit 4
}
now_epoch=$(date -u +%s)
remaining_seconds=$((ca_end_epoch - now_epoch))
if [ "$remaining_seconds" -le 0 ]; then
    echo "La autoridad certificadora ya ha caducado." >&2
    exit 4
fi
ca_remaining_days=$((remaining_seconds / 86400))
if [ "$ca_remaining_days" -lt 1 ]; then
    echo "La autoridad certificadora vence en menos de un día; no se puede emitir un certificado válido." >&2
    exit 4
fi
if [ "$validity_mode" = "indefinite" ]; then
    validity_days=$ca_remaining_days
elif [ "$validity_days" -gt "$ca_remaining_days" ]; then
    echo "La duración solicitada supera la vigencia restante de la autoridad certificadora." >&2
    exit 4
fi
export EASYRSA_CERT_EXPIRE="$validity_days"

if [ ! -s "$pki/issued/$name.crt" ]; then
    "$EASYRSA_BIN" build-client-full "$name" nopass
fi
if grep -F "/CN=$name" "$pki/index.txt" | grep -q '^R'; then
    echo "El certificado de $name está revocado." >&2
    exit 3
fi
profile=/exports/$name.ovpn
{
    cat <<EOF
client
dev tun
proto $profile_protocol
remote $OPENVPN_LAB_REMOTE_HOST $OPENVPN_LAB_PORT
resolv-retry infinite
nobind
persist-key
persist-tun
remote-cert-tls server
auth SHA256
data-ciphers AES-256-GCM:AES-128-GCM:CHACHA20-POLY1305
auth-nocache
verb 3
<ca>
EOF
    cat "$pki/ca.crt"
    cat <<EOF
</ca>
<cert>
EOF
    sed -n '/-----BEGIN CERTIFICATE-----/,/-----END CERTIFICATE-----/p' "$pki/issued/$name.crt"
    cat <<EOF
</cert>
<key>
EOF
    cat "$pki/private/$name.key"
    cat <<EOF
</key>
<tls-crypt>
EOF
    cat "$pki/tls-crypt.key"
    cat <<EOF
</tls-crypt>
EOF
} > "$profile"
chown "$OPENVPN_LAB_HOST_UID:$OPENVPN_LAB_HOST_GID" "$profile"
chmod 0600 "$profile"
printf 'Perfil de laboratorio creado: %s
' "$profile"
