#!/usr/bin/env bash
set -Eeuo pipefail
fail() { printf 'Error: %s\n' "$*" >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
if (( EUID != 0 )); then exec sudo bash "$ROOT/deploy/scripts/prepare-web-install.sh"; fi
USER_NAME=${SUDO_USER:-}
[[ -n $USER_NAME && $USER_NAME != root ]] || fail 'Ejecuta con sudo desde tu cuenta habitual.'
HOME_DIR=$(getent passwd "$USER_NAME" | cut -d: -f6)
[[ $ROOT == "$HOME_DIR"/* ]] || fail 'El proyecto debe estar en la carpeta personal del usuario.'
[[ -r /etc/os-release ]] || fail 'No se identifica el sistema.'
. /etc/os-release
[[ $ID == debian && ${VERSION_ID:-} == 13 ]] || fail 'Se requiere Debian 13.'
[[ ! -e /var/lib/openvpn-manager/app/openvpn_manager.sqlite3 && ! -e /etc/openvpn-manager/lab.env && ! -e /etc/nginx/sites-enabled/openvpn-manager.conf && ! -e /etc/systemd/system/openvpn-manager.service ]] || fail 'Ya existe una instalación. Conserva sus datos y utiliza una instalación limpia.'
[[ ! -e "$ROOT/backend/data/openvpn_manager_dev.sqlite3" ]] || fail 'La fuente contiene una base de datos de desarrollo.'
HTTP_PORT=${HTTP_PORT:-80}
HTTPS_PORT=${HTTPS_PORT:-443}
for p in "$HTTP_PORT" "$HTTPS_PORT"; do
  [[ $p =~ ^[0-9]{1,5}$ ]] && (( 10#$p >= 1 && 10#$p <= 65535 )) || fail 'Puerto web inválido.'
done
[[ $HTTP_PORT != "$HTTPS_PORT" ]] || fail 'Los puertos web deben ser diferentes.'
if command -v ss >/dev/null; then
  for p in "$HTTP_PORT" "$HTTPS_PORT" 8000; do
    ! ss -H -ltn "sport = :$p" | grep -q . || fail "El puerto TCP $p está ocupado."
  done
fi
printf 'Se prepararán dependencias y servicios. La cuenta y la VPN se configuran en la web.\n'
read -r -p '¿Continuar? [s/N]: ' answer
[[ ${answer,,} == s || ${answer,,} == si ]] || exit 0
if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
  bash "$ROOT/deploy/scripts/install-debian-dependencies.sh"
  if [[ -r /etc/profile.d/openvpn-manager-node.sh ]]; then . /etc/profile.d/openvpn-manager-node.sh; fi
else
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y ca-certificates curl nginx openssl python3 python3-venv python3-pip sudo iproute2
fi
if [[ -r /etc/profile.d/openvpn-manager-node.sh ]]; then . /etc/profile.d/openvpn-manager-node.sh; fi
command -v node >/dev/null && command -v npm >/dev/null || fail 'Se requiere Node.js 24 y npm para compilar la web.'
node -e 'if (+process.versions.node.split(".")[0] < 24) process.exit(1)' || fail 'Se requiere Node.js 24 o posterior.'
runuser -u "$USER_NAME" -- python3 -m venv "$ROOT/backend/.venv"
runuser -u "$USER_NAME" -- "$ROOT/backend/.venv/bin/pip" install --disable-pip-version-check -r "$ROOT/backend/requirements.txt"
(cd "$ROOT/frontend" && runuser -u "$USER_NAME" -- npm ci --no-audit --no-fund && runuser -u "$USER_NAME" -- npm run build)
install -d -m 0755 /var/www/openvpn-manager /usr/local/libexec
cp -a "$ROOT/frontend/dist/." /var/www/openvpn-manager/
# Ensure Nginx can read public assets regardless of the caller's umask.
chown -R root:root /var/www/openvpn-manager
find /var/www/openvpn-manager -type d -exec chmod 0755 {} +
find /var/www/openvpn-manager -type f -exec chmod 0644 {} +
install -o root -g root -m 0755 "$ROOT/deploy/scripts/openvpn-manager-ssl-apply" /usr/local/sbin/openvpn-manager-ssl-apply
CERT=/etc/ssl/certs/openvpn-manager-dev.crt
KEY=/etc/ssl/private/openvpn-manager-dev.key
if [[ ! -e $CERT && ! -e $KEY ]]; then
  HOST_IP=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i=1;i<=NF;i++) if ($i=="src") {print $(i+1); exit}}' || true)
  HOST_IP=${HOST_IP:-$(hostname -I | awk '{print $1}')}
  [[ $HOST_IP =~ ^[0-9.]+$ ]] || fail 'No se pudo determinar la IPv4 local.'
  openssl req -x509 -nodes -newkey rsa:3072 -days 825 -keyout "$KEY" -out "$CERT" -subj "/CN=$HOST_IP" -addext "subjectAltName=IP:$HOST_IP" >/dev/null 2>&1
  chmod 0600 "$KEY"
elif [[ ! -s $CERT || ! -s $KEY ]]; then
  fail 'El certificado HTTPS existente está incompleto.'
fi
GROUP_NAME=$(id -gn "$USER_NAME")
cat > /etc/systemd/system/openvpn-manager.service <<EOF
[Unit]
Description=OpenVPN Manager API
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=simple
User=$USER_NAME
Group=$GROUP_NAME
WorkingDirectory=$ROOT/backend
Environment=PYTHONUNBUFFERED=1
Environment=OPENVPN_COOKIE_SECURE=true
Environment=OPENVPN_MANAGER_HTTPS_PORT=$HTTPS_PORT
ExecStart=$ROOT/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1
Restart=on-failure
RestartSec=3
TimeoutStopSec=30
UMask=0077

[Install]
WantedBy=multi-user.target
EOF
sed -e "s/__HTTP_PORT__/$HTTP_PORT/g" -e "s/__HTTPS_PORT__/$HTTPS_PORT/g" "$ROOT/deploy/nginx/openvpn-manager.conf" > /etc/nginx/sites-available/openvpn-manager.conf
if [[ -L /etc/nginx/sites-enabled/default && $(readlink -f /etc/nginx/sites-enabled/default) == /etc/nginx/sites-available/default ]]; then
  rm /etc/nginx/sites-enabled/default
fi
ln -s /etc/nginx/sites-available/openvpn-manager.conf /etc/nginx/sites-enabled/openvpn-manager.conf
nginx -t
systemctl daemon-reload
"$ROOT/deploy/scripts/install-openvpn-manager-lab-reconfigure" --app-user "$USER_NAME" --app-unit openvpn-manager.service --app-root "$ROOT" --bind-address 0.0.0.0 --remote-host "${HOST_IP:-$(hostname -I | awk '{print $1}')}" --port 1194 --protocol udp --vpn-network 10.77.0.0/24
SETUP_TOKEN=$(openssl rand -hex 32)
SETUP_TOKEN_FILE=/var/lib/openvpn-manager/app/setup-token
install -o "$USER_NAME" -g "$GROUP_NAME" -m 0600 /dev/null "$SETUP_TOKEN_FILE"
printf '%s\n' "$SETUP_TOKEN" > "$SETUP_TOKEN_FILE"
systemctl enable --now openvpn-manager.service nginx
nginx -t
systemctl reload nginx
printf '\nCódigo de instalación de un solo uso: %s\n' "$SETUP_TOKEN"
printf 'Guárdalo hasta crear el administrador. No lo compartas.\n'
printf '\nAbre https://%s:%s/ para completar el asistente web.\n' "${HOST_IP:-$(hostname -I | awk '{print $1}')}" "$HTTPS_PORT"
