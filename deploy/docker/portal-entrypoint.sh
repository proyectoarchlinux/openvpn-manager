#!/bin/sh
set -eu

: "${OPENVPN_MANAGER_HTTPS_PORT:=443}"
: "${OPENVPN_MANAGER_TLS_CERTIFICATE:=/data/tls/portal.crt}"
: "${OPENVPN_MANAGER_TLS_KEY:=/data/tls/portal.key}"
: "${OPENVPN_MANAGER_PUBLIC_HOST:=localhost}"

install -d -o root -g openvpn-manager -m 0750 /run/openvpn-manager
mkdir -p /data/tls /data/ssl-backups /run /tmp /var/cache/nginx /var/lib/nginx
chown openvpn-manager:openvpn-manager /data
chmod 0750 /data
chown root:root /data/tls /data/ssl-backups
chmod 0755 /data/tls
chmod 0700 /data/ssl-backups

# The first boot is usable immediately; administrators can replace this certificate in Settings.
if [ ! -s "$OPENVPN_MANAGER_TLS_CERTIFICATE" ] || [ ! -s "$OPENVPN_MANAGER_TLS_KEY" ]; then
    cert_dir=$(dirname "$OPENVPN_MANAGER_TLS_CERTIFICATE")
    key_dir=$(dirname "$OPENVPN_MANAGER_TLS_KEY")
    mkdir -p "$cert_dir" "$key_dir"
    openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
        -subj "/CN=${OPENVPN_MANAGER_PUBLIC_HOST}" \
        -keyout "${OPENVPN_MANAGER_TLS_KEY}.new" \
        -out "${OPENVPN_MANAGER_TLS_CERTIFICATE}.new"
    chmod 0600 "${OPENVPN_MANAGER_TLS_KEY}.new"
    chmod 0644 "${OPENVPN_MANAGER_TLS_CERTIFICATE}.new"
    chown root:root "${OPENVPN_MANAGER_TLS_KEY}.new" "${OPENVPN_MANAGER_TLS_CERTIFICATE}.new"
    mv -f "${OPENVPN_MANAGER_TLS_KEY}.new" "$OPENVPN_MANAGER_TLS_KEY"
    mv -f "${OPENVPN_MANAGER_TLS_CERTIFICATE}.new" "$OPENVPN_MANAGER_TLS_CERTIFICATE"
fi

export OPENVPN_MANAGER_HTTPS_PORT OPENVPN_MANAGER_TLS_CERTIFICATE OPENVPN_MANAGER_TLS_KEY
envsubst '${OPENVPN_MANAGER_HTTPS_PORT} ${OPENVPN_MANAGER_TLS_CERTIFICATE} ${OPENVPN_MANAGER_TLS_KEY}' \
    < /usr/local/share/openvpn-manager/nginx.conf.template \
    > /etc/nginx/nginx.conf

PYTHONPATH=/opt/openvpn-manager/backend /opt/openvpn-manager/venv/bin/python /opt/openvpn-manager/bootstrap.py
chown openvpn-manager:openvpn-manager "${OPENVPN_MANAGER_DB_PATH:-/data/openvpn_manager.sqlite3}"
chmod 0600 "${OPENVPN_MANAGER_DB_PATH:-/data/openvpn_manager.sqlite3}"
nginx -t
exec /usr/bin/supervisord -c /etc/supervisor/supervisord.conf
