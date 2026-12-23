#!/usr/bin/env bash
set -Eeuo pipefail

fail() { printf 'Error: %s\n' "$*" >&2; exit 1; }
APP_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
[[ ! -e /etc/nginx/sites-available/openvpn-manager && ! -L /etc/nginx/sites-available/openvpn-manager && ! -e /etc/nginx/sites-enabled/openvpn-manager && ! -L /etc/nginx/sites-enabled/openvpn-manager ]] || fail Existing_Nginx_configuration_detected
[[ ! -e /etc/ssl/certs/openvpn-manager-dev.crt || -s /etc/ssl/private/openvpn-manager-dev.key ]] && [[ ! -e /etc/ssl/private/openvpn-manager-dev.key || -s /etc/ssl/certs/openvpn-manager-dev.crt ]] || fail Incomplete_existing_TLS_pair

if [[ ${EUID} -ne 0 ]]; then
  command -v sudo >/dev/null 2>&1 || fail 'instala sudo y vuelve a ejecutar el asistente.'
  exec sudo -- "$APP_ROOT/deploy/scripts/install-openvpn-manager.sh"
fi
[[ -r /etc/os-release ]] || fail 'no se pudo identificar Debian.'
. /etc/os-release
[[ $ID == debian && $VERSION_ID == 13 ]] || fail 'este asistente requiere Debian 13 (trixie).'
command -v systemctl >/dev/null 2>&1 || fail 'se requiere systemd.'
[[ -t 0 ]] || fail 'ejecuta el asistente desde una terminal interactiva.'

APP_USER=${SUDO_USER:-}
if [[ -z $APP_USER ]]; then
  read -r -p 'Usuario Linux que ejecutará el portal: ' APP_USER
fi
[[ $APP_USER =~ ^[a-z_][a-z0-9_-]*[$]?$ ]] || fail 'el usuario Linux no es válido.'
getent passwd "$APP_USER" >/dev/null || fail "no existe el usuario $APP_USER."
[[ $APP_USER != root ]] || fail 'el portal no debe ejecutarse como root.'
APP_HOME=$(getent passwd "$APP_USER" | cut -d: -f6)
[[ $APP_ROOT == "$APP_HOME"/* ]] || fail 'clona el proyecto dentro de la carpeta personal del usuario del portal.'
[[ -f $APP_ROOT/backend/requirements.txt && -f $APP_ROOT/frontend/package.json ]] || fail 'ejecuta el asistente desde la carpeta del proyecto.'

DEFAULT_BIND=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i=1;i<=NF;i++) if ($i=="src") {print $(i+1); exit}}' || true)
[[ -n $DEFAULT_BIND ]] || DEFAULT_BIND=$(hostname -I | awk '{print $1}')

printf '\nOpenVPN Manager · Asistente de instalación · Paso 1 de 3\n'
printf 'Configura el listener que usará el servidor VPN.\n\n'
read -r -p 'Nombre visible [Servidor VPN]: ' SERVER_NAME
SERVER_NAME=${SERVER_NAME:-Servidor VPN}
read -r -p "IP o DNS público [$DEFAULT_BIND]: " PUBLIC_HOST
PUBLIC_HOST=${PUBLIC_HOST:-$DEFAULT_BIND}
read -r -p 'Dirección local de escucha [todas las interfaces]: ' BIND_ADDRESS
BIND_ADDRESS=${BIND_ADDRESS:-0.0.0.0}
read -r -p 'Protocolo UDP o TCP [UDP]: ' PROTOCOL
PROTOCOL=${PROTOCOL:-udp}; PROTOCOL=${PROTOCOL,,}
[[ $PROTOCOL == udp || $PROTOCOL == tcp ]] || fail 'elige UDP o TCP.'
read -r -p 'Puerto VPN [1194]: ' PORT
PORT=${PORT:-1194}
[[ $PORT =~ ^[0-9]{1,5}$ ]] && (( PORT >= 1 && PORT <= 65535 )) || fail 'el puerto debe estar entre 1 y 65535.'
read -r -p 'Red privada VPN [10.77.0.0/24]: ' VPN_NETWORK
VPN_NETWORK=${VPN_NETWORK:-10.77.0.0/24}
read -r -p 'Puerto HTTP del panel [80]: ' WEB_HTTP_PORT
WEB_HTTP_PORT=${WEB_HTTP_PORT:-80}
read -r -p 'Puerto HTTPS del panel [443]: ' WEB_HTTPS_PORT
WEB_HTTPS_PORT=${WEB_HTTPS_PORT:-443}

printf '\nOpenVPN Manager · Asistente de instalación · Paso 2 de 3\n'
printf 'Define DNS, redes y salida a Internet que se propondrán en perfiles nuevos.\n\n'
read -r -p 'DNS separados por comas [1.1.1.1,9.9.9.9]: ' DNS_SERVERS
DNS_SERVERS=${DNS_SERVERS:-1.1.1.1,9.9.9.9}
read -r -p 'Rutas privadas CIDR separadas por comas (vacío si ninguna): ' ROUTES
read -r -p 'Salida a Internet: split o full_tunnel [split]: ' INTERNET_ROUTING
INTERNET_ROUTING=${INTERNET_ROUTING:-split}; INTERNET_ROUTING=${INTERNET_ROUTING,,}
[[ $INTERNET_ROUTING == split || $INTERNET_ROUTING == full_tunnel ]] || fail 'elige split o full_tunnel.'
read -r -p 'Autenticación: certificado_only o certificado_y_contraseña [certificado_only]: ' AUTH_MODE
AUTH_MODE=${AUTH_MODE:-certificado_only}; AUTH_MODE=${AUTH_MODE,,}
case $AUTH_MODE in certificado_only|certificado) AUTH_MODE=certificate_only ;; certificado_y_contraseña|certificado_y_contrasena|password) AUTH_MODE=certificate_and_password ;; esac
[[ $AUTH_MODE == certificate_only || $AUTH_MODE == certificate_and_password ]] || fail 'opción de autenticación no válida.'

# Validate every network value before installing packages or changing services.
validate_ipv4() {
  local value=$1 octet
  local -a octets=()
  IFS='.' read -r -a octets <<< "$value"
  [[ ${#octets[@]} -eq 4 ]] || return 1
  for octet in "${octets[@]}"; do
    [[ $octet =~ ^[0-9]{1,3}$ ]] || return 1
    (( 10#$octet <= 255 )) || return 1
  done
}
validate_dns_name() {
  local host=$1 label
  local -a labels=()
  [[ -n $host && ${#host} -le 253 && $host != .* && $host != *. ]] || return 1
  IFS='.' read -r -a labels <<< "$host"
  for label in "${labels[@]}"; do
    [[ -n $label && ${#label} -le 63 && $label =~ ^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?$ ]] || return 1
  done
}
validate_cidr() {
  local value=$1 address prefix
  [[ $value == */* ]] || return 1
  address=${value%/*}
  prefix=${value##*/}
  validate_ipv4 "$address" || return 1
  [[ $prefix =~ ^[0-9]{1,2}$ ]] && (( 10#$prefix <= 32 ))
}
validate_private_vpn_network() {
  local network=$1 address prefix first second
  validate_cidr "$network" || return 1
  address=${network%/*}
  prefix=${network##*/}
  (( 10#$prefix >= 16 && 10#$prefix <= 29 )) || return 1
  IFS='.' read -r first second _ <<< "$address"
  (( 10#$first == 10 )) ||
    (( 10#$first == 172 && 10#$second >= 16 && 10#$second <= 31 )) ||
    (( 10#$first == 192 && 10#$second == 168 ))
}

[[ -n $SERVER_NAME && ${#SERVER_NAME} -le 64 ]] || fail Server_name_must_be_1_to_64_characters
[[ $BIND_ADDRESS == 0.0.0.0 ]] || validate_ipv4 "$BIND_ADDRESS" || fail Bind_address_must_be_an_IPv4_address
if ! validate_ipv4 "$PUBLIC_HOST"; then
  validate_dns_name "$PUBLIC_HOST" || fail Public_host_must_be_an_IPv4_address_or_DNS_name
fi
validate_private_vpn_network "$VPN_NETWORK" || fail VPN_network_must_be_private_IPv4_CIDR_with_prefix_16_to_29
validate_port() {
  local value=$1
  [[ $value =~ ^[0-9]{1,5}$ ]] || return 1
  (( 10#$value >= 1 && 10#$value <= 65535 ))
}
validate_port "$WEB_HTTP_PORT" || fail Http_port_must_be_between_1_and_65535
validate_port "$WEB_HTTPS_PORT" || fail Https_port_must_be_between_1_and_65535
(( 10#$WEB_HTTP_PORT != 10#$WEB_HTTPS_PORT )) || fail Web_ports_must_be_different
if [[ $PROTOCOL == tcp ]] && { (( 10#$PORT == 10#$WEB_HTTP_PORT )) || (( 10#$PORT == 10#$WEB_HTTPS_PORT )); }; then
  fail OpenVPN_TCP_port_conflicts_with_a_web_port
fi
if command -v ss >/dev/null 2>&1; then
  for web_port in "$WEB_HTTP_PORT" "$WEB_HTTPS_PORT"; do
    if ss -H -ltn "sport = :$web_port" | grep -q .; then
      fail A_selected_web_port_is_already_in_use
    fi
  done
  if [[ $PROTOCOL == udp ]]; then
    ss -H -lun "sport = :$PORT" | grep -q . && fail The_selected_OpenVPN_UDP_port_is_already_in_use
  else
    ss -H -ltn "sport = :$PORT" | grep -q . && fail The_selected_OpenVPN_TCP_port_is_already_in_use
  fi
fi
DNS_SERVERS=${DNS_SERVERS//[[:space:]]/}
[[ $DNS_SERVERS != ,* && $DNS_SERVERS != *, && $DNS_SERVERS != *,,* ]] || fail DNS_list_contains_an_empty_value
IFS=',' read -r -a DNS_ITEMS <<< "$DNS_SERVERS"
(( ${#DNS_ITEMS[@]} >= 1 && ${#DNS_ITEMS[@]} <= 8 )) || fail Provide_between_1_and_8_DNS_IP_addresses
for dns in "${DNS_ITEMS[@]}"; do
  validate_ipv4 "$dns" || fail DNS_entries_must_be_IPv4_addresses
done
ROUTES=${ROUTES//[[:space:]]/}
if [[ -n $ROUTES ]]; then
  [[ $ROUTES != ,* && $ROUTES != *, && $ROUTES != *,,* ]] || fail Routes_list_contains_an_empty_value
  IFS=',' read -r -a ROUTE_ITEMS <<< "$ROUTES"
  (( ${#ROUTE_ITEMS[@]} <= 32 )) || fail Provide_no_more_than_32_routes
  for route in "${ROUTE_ITEMS[@]}"; do
    validate_cidr "$route" || fail Routes_must_be_valid_IPv4_CIDR_ranges
  done
fi

printf '\nOpenVPN Manager · Asistente de instalación · Paso 3 de 3\n'
printf 'Al confirmar se instalarán dependencias, se compilará la web, se configurará HTTPS y se arrancarán API, Nginx y OpenVPN.\n\n'
printf 'Puertos web: HTTP %s, HTTPS %s\n' "$WEB_HTTP_PORT" "$WEB_HTTPS_PORT"
printf 'Servidor: %s\nDestino de perfiles: %s:%s/%s\nListener local: %s\nRed VPN: %s\nDNS: %s\nRutas: %s\nSalida: %s\nAutenticación: %s\n' \
  "$SERVER_NAME" "$PUBLIC_HOST" "$PORT" "$PROTOCOL" "$BIND_ADDRESS" "$VPN_NETWORK" "$DNS_SERVERS" "${ROUTES:-ninguna}" "$INTERNET_ROUTING" "$AUTH_MODE"
read -r -p '¿Continuar con la instalación en esta máquina? [s/N]: ' CONFIRM
[[ ${CONFIRM,,} == s || ${CONFIRM,,} == si ]] || { printf 'Instalación cancelada; no se modificó el sistema.\n'; exit 0; }

[[ ! -e $APP_ROOT/backend/data/openvpn_manager_dev.sqlite3 ]] || fail 'el proyecto contiene una base de desarrollo. Retírala antes de una instalación limpia.'
[[ ! -e /var/lib/openvpn-manager/app/openvpn_manager.sqlite3 ]] || fail 'ya existe una instalación en /var/lib/openvpn-manager/app.'

printf '\n[1/5] Instalando dependencias oficiales de Debian, Docker y Node.js LTS...\n'
bash "$APP_ROOT/deploy/scripts/install-debian-dependencies.sh"

NODE_BIN=$(find /opt/openvpn-manager/nodejs -maxdepth 4 -type f -path '*/bin/node' -print -quit | xargs -r dirname)
[[ -x $NODE_BIN/npm ]] || fail 'no se encontró npm de Node.js LTS.'
export PATH="$NODE_BIN:$PATH"
printf '\n[2/5] Preparando API y compilando el panel...\n'
python3 -m venv "$APP_ROOT/backend/.venv"
"$APP_ROOT/backend/.venv/bin/pip" install --disable-pip-version-check -r "$APP_ROOT/backend/requirements.txt"
(cd "$APP_ROOT/frontend" && "$NODE_BIN/npm" ci --no-audit --no-fund && "$NODE_BIN/npm" run build)
install -d -o root -g root -m 0755 /var/www/openvpn-manager
cp -a "$APP_ROOT/frontend/dist/." /var/www/openvpn-manager/
chown -R root:root /var/www/openvpn-manager
find /var/www/openvpn-manager -type d -exec chmod 0755 {} +
find /var/www/openvpn-manager -type f -exec chmod 0644 {} +

printf '\n[3/5] Configurando servicio web y HTTPS inicial...\n'
install -d -m 0755 /etc/ssl/certs /etc/ssl/private
if [[ ! -s /etc/ssl/certs/openvpn-manager-dev.crt || ! -s /etc/ssl/private/openvpn-manager-dev.key ]]; then
  case $PUBLIC_HOST in
    *[!0-9.]* ) SAN=DNS:$PUBLIC_HOST ;;
    * ) SAN=IP:$PUBLIC_HOST ;;
  esac
  openssl req -x509 -nodes -newkey rsa:3072 -days 825 -keyout /etc/ssl/private/openvpn-manager-dev.key \
    -out /etc/ssl/certs/openvpn-manager-dev.crt -subj "/CN=$PUBLIC_HOST" -addext "subjectAltName=$SAN" >/dev/null 2>&1
fi
chmod 0600 /etc/ssl/private/openvpn-manager-dev.key
cat > /etc/systemd/system/openvpn-manager.service <<UNIT
[Unit]
Description=OpenVPN Manager API
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=simple
User=$APP_USER
Group=$(id -gn "$APP_USER")
WorkingDirectory=$APP_ROOT/backend
Environment=PYTHONUNBUFFERED=1
Environment=OPENVPN_COOKIE_SECURE=true
Environment=OPENVPN_MANAGER_HTTPS_PORT=$WEB_HTTPS_PORT
ExecStart=$APP_ROOT/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1
Restart=on-failure
RestartSec=3
TimeoutStopSec=30
UMask=0077

[Install]
WantedBy=multi-user.target
UNIT
NGINX_CONFIG_TMP=$(mktemp)
sed -e "s/__HTTP_PORT__/$WEB_HTTP_PORT/g" -e "s/__HTTPS_PORT__/$WEB_HTTPS_PORT/g" "$APP_ROOT/deploy/nginx/openvpn-manager.conf" > "$NGINX_CONFIG_TMP"
install -o root -g root -m 0644 "$NGINX_CONFIG_TMP" /etc/nginx/sites-available/openvpn-manager
rm -f -- "$NGINX_CONFIG_TMP"
NGINX_DEFAULT=/etc/nginx/sites-enabled/default
if [[ -L $NGINX_DEFAULT ]]; then
  [[ $(readlink -f "$NGINX_DEFAULT") == /etc/nginx/sites-available/default ]] || fail 'el sitio default de Nginx apunta a otra configuración.'
  rm -f -- "$NGINX_DEFAULT"
elif [[ -e $NGINX_DEFAULT ]]; then
  fail 'el sitio default de Nginx es un archivo personalizado; no se ha sobrescrito.'
fi
ln -sfn /etc/nginx/sites-available/openvpn-manager /etc/nginx/sites-enabled/openvpn-manager
nginx -t
systemctl enable --now nginx
systemctl daemon-reload

printf '\n[4/5] Instalando y arrancando OpenVPN y el puente de control...\n'
"$APP_ROOT/deploy/scripts/install-openvpn-manager-lab-reconfigure" \
  --app-user "$APP_USER" --app-unit openvpn-manager.service --app-root "$APP_ROOT" \
  --bind-address "$BIND_ADDRESS" --remote-host "$PUBLIC_HOST" --port "$PORT" \
  --protocol "$PROTOCOL" --vpn-network "$VPN_NETWORK"

DB_PATH=/var/lib/openvpn-manager/app/openvpn_manager.sqlite3
(cd "$APP_ROOT/backend" && runuser -u "$APP_USER" -- env OPENVPN_MANAGER_DB_PATH="$DB_PATH" SERVER_NAME="$SERVER_NAME" PUBLIC_HOST="$PUBLIC_HOST" \
  PROTOCOL="$PROTOCOL" PORT="$PORT" VPN_NETWORK="$VPN_NETWORK" DNS_SERVERS="$DNS_SERVERS" ROUTES="$ROUTES" \
  INTERNET_ROUTING="$INTERNET_ROUTING" AUTH_MODE="$AUTH_MODE" "$APP_ROOT/backend/.venv/bin/python" - <<'PY'
import json, os, sqlite3
from contextlib import closing
from datetime import datetime, timezone
from app.main import ServerConfig, initialize_database, open_database

initialize_database()
config = ServerConfig(
    server_name=os.environ['SERVER_NAME'], public_host=os.environ['PUBLIC_HOST'],
    protocol=os.environ['PROTOCOL'], port=int(os.environ['PORT']), vpn_network=os.environ['VPN_NETWORK'],
    dns_servers=[item.strip() for item in os.environ['DNS_SERVERS'].split(',') if item.strip()],
    routes=[item.strip() for item in os.environ['ROUTES'].split(',') if item.strip()],
    internet_routing=os.environ['INTERNET_ROUTING'], authentication=os.environ['AUTH_MODE'],
)
now = datetime.now(timezone.utc).isoformat()
serialized = config.model_dump_json()
with closing(open_database()) as db:
    with db:
        db.execute('INSERT OR REPLACE INTO server_config (id, config_json, updated_at) VALUES (1, ?, ?)', (serialized, now))
        db.execute('INSERT OR REPLACE INTO server_config_active (id, config_json, applied_at, applied_by) VALUES (1, ?, ?, ?)', (serialized, now, 'installer'))
        db.execute("INSERT INTO server_config_events (event_type, actor, created_at) VALUES ('server_config.saved', 'installer', ?)", (now,))
        db.execute("INSERT INTO server_config_events (event_type, actor, created_at) VALUES ('server_config.activated', 'installer', ?)", (now,))
PY
)
systemctl restart openvpn-manager.service

CONTROL_SOCKET=/var/lib/openvpn-manager/lab/exports/control.sock
for attempt in $(seq 1 30); do
    [[ -S $CONTROL_SOCKET ]] && break
    sleep 1
done
[[ -S $CONTROL_SOCKET ]] || fail 'el puente de control de OpenVPN no creó su socket.'
(
    cd "$APP_ROOT/backend"
    OPENVPN_LAB_EXPORTS_DIR=/var/lib/openvpn-manager/lab/exports     OPENVPN_LAB_CONTROL_SOCKET="$CONTROL_SOCKET"     DNS_SERVERS="$DNS_SERVERS" ROUTES="$ROUTES" INTERNET_ROUTING="$INTERNET_ROUTING"     "$APP_ROOT/backend/.venv/bin/python" - <<'PYTHON'
import os
from app.vpn_lab import apply_server_policy

dns_servers = [value.strip() for value in os.environ['DNS_SERVERS'].split(',') if value.strip()]
routes = [value.strip() for value in os.environ['ROUTES'].split(',') if value.strip()]
result = apply_server_policy(dns_servers, routes, os.environ['INTERNET_ROUTING'])
if result.get('ok') is not True:
    raise SystemExit(f"No se pudo aplicar la configuración inicial: {result}")
print('DNS, rutas y salida a Internet aplicados al servidor OpenVPN.')
PYTHON
)
nginx -t && systemctl reload nginx

printf '\n[5/5] Comprobando servicios y contenedor...\n'
systemctl is-active --quiet nginx && systemctl is-active --quiet openvpn-manager.service && systemctl is-active --quiet openvpn-manager-lab.service || fail 'uno de los servicios no quedó activo.'
docker ps --filter name=openvpn-manager-openvpn --format '{{.Names}} {{.Status}}' | grep -q openvpn-manager-openvpn || fail 'el contenedor OpenVPN no aparece en ejecución.'
HTTP_CODE=$(curl -k -sS -o /dev/null -w '%{http_code}' https://127.0.0.1:$WEB_HTTPS_PORT/)
[[ $HTTP_CODE == 200 ]] || fail "el panel web respondió HTTP $HTTP_CODE."
printf '\nInstalación completada.\nAbre https://%s:%s/ para crear la cuenta administradora inicial.\n' "$PUBLIC_HOST" "$WEB_HTTPS_PORT"
printf 'El certificado HTTPS inicial es autofirmado; puedes sustituirlo después desde Configuración.\n'
