#!/bin/sh
set -eu

fail() {
  printf 'Error: %s\n' "$*" >&2
  exit 1
}

[ "$(id -u)" -eq 0 ] || fail 'ejecuta este instalador con sudo.'
[ -r /etc/os-release ] || fail 'no se pudo identificar la distribución.'
. /etc/os-release
[ "$ID" = debian ] || fail 'este instalador requiere Debian.'
[ "$VERSION_ID" = 13 ] || fail 'este instalador está preparado para Debian 13 (trixie).'
command -v apt-get >/dev/null 2>&1 || fail 'apt-get no está disponible.'
command -v systemctl >/dev/null 2>&1 || fail 'systemd no está disponible.'

ARCH=$(dpkg --print-architecture)
case "$ARCH" in
  amd64) NODE_ARCH=x64 ;;
  arm64) NODE_ARCH=arm64 ;;
  *) fail "arquitectura no soportada para Node.js LTS: $ARCH." ;;
esac

for package in docker.io docker-compose docker-doc docker-buildx podman-docker containerd runc; do
  if dpkg -s "$package" >/dev/null 2>&1; then
    fail "se detectó el paquete $package. Revisa la migración de Docker antes de instalar; no se eliminará ningún paquete ni contenedor."
  fi
done

printf '%s\n' 'Instalando dependencias base de Debian...'
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y \
  ca-certificates \
  curl \
  gnupg \
  git   sudo \
  openssl \
  xz-utils \
  python3 \
  python3-venv \
  python3-pip \
  python3-dev \
  build-essential \
  pkg-config \
  libffi-dev \
  libssl-dev \
  nginx

printf '%s\n' 'Configurando el repositorio oficial de Docker...'
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc

DOCKER_SOURCES=/etc/apt/sources.list.d/docker.sources
if [ -e "$DOCKER_SOURCES" ] && ! grep -Fq 'URIs: https://download.docker.com/linux/debian' "$DOCKER_SOURCES"; then
  fail "$DOCKER_SOURCES ya existe con otro origen; no se ha sobrescrito."
fi
cat > "$DOCKER_SOURCES" <<EOF
Types: deb
URIs: https://download.docker.com/linux/debian
Suites: trixie
Components: stable
Architectures: $ARCH
Signed-By: /etc/apt/keyrings/docker.asc
EOF

apt-get update
apt-get install -y \
  docker-ce \
  docker-ce-cli \
  containerd.io \
  docker-buildx-plugin \
  docker-compose-plugin
systemctl enable --now docker

NODE_MAJOR=$(printenv OPENVPN_MANAGER_NODE_MAJOR 2>/dev/null || printf '24')
case "$NODE_MAJOR" in
  ''|*[!0-9]*) fail 'OPENVPN_MANAGER_NODE_MAJOR debe ser un número, por ejemplo 24.' ;;
esac
[ "$NODE_MAJOR" -ge 24 ] || fail 'se requiere Node.js 24 LTS o posterior.'

printf 'Buscando la última versión LTS de Node.js %s...\n' "$NODE_MAJOR"
NODE_VERSION=$(
  python3 - "$NODE_MAJOR" <<'PY'
import json
import sys
import urllib.request

major = int(sys.argv[1])
with urllib.request.urlopen("https://nodejs.org/dist/index.json", timeout=30) as response:
    releases = json.load(response)
versions = [item["version"] for item in releases if item.get("lts") and int(item["version"].split(".")[0][1:]) == major]
if not versions:
    raise SystemExit(f"No se encontró una versión LTS de Node.js {major}.")
print(versions[0])
PY
)

NODE_ROOT=/opt/openvpn-manager/nodejs
NODE_INSTALL="$NODE_ROOT/node-$NODE_VERSION"
if [ ! -x "$NODE_INSTALL/bin/node" ] || [ "$("$NODE_INSTALL/bin/node" --version 2>/dev/null || true)" != "$NODE_VERSION" ]; then
  [ ! -e "$NODE_INSTALL" ] || fail "existe una instalación incompleta de Node.js en $NODE_INSTALL; no se ha borrado."
  TEMP_DIR=$(mktemp -d)
  trap 'rm -rf "$TEMP_DIR"' EXIT HUP INT TERM
  ARCHIVE="node-$NODE_VERSION-linux-$NODE_ARCH.tar.xz"
  curl -fsSL "https://nodejs.org/dist/$NODE_VERSION/$ARCHIVE" -o "$TEMP_DIR/$ARCHIVE"
  curl -fsSL "https://nodejs.org/dist/$NODE_VERSION/SHASUMS256.txt" -o "$TEMP_DIR/SHASUMS256.txt"
  (cd "$TEMP_DIR" && grep -F "  $ARCHIVE" SHASUMS256.txt | sha256sum --check --status) \
    || fail 'la verificación SHA-256 del paquete Node.js falló.'
  install -d -m 0755 "$NODE_ROOT"
  mkdir "$TEMP_DIR/unpacked"
  tar -xJf "$TEMP_DIR/$ARCHIVE" -C "$TEMP_DIR/unpacked" --strip-components=1
  mv "$TEMP_DIR/unpacked" "$NODE_INSTALL"
fi

install -d -m 0755 /etc/profile.d
cat > /etc/profile.d/openvpn-manager-node.sh <<EOF
# Node.js LTS installed for OpenVPN Manager.
export PATH="$NODE_INSTALL/bin:\$PATH"
EOF
chmod 0644 /etc/profile.d/openvpn-manager-node.sh
export PATH="$NODE_INSTALL/bin:$PATH"

printf '\n%s\n' 'Dependencias instaladas:'
python3 --version
"$NODE_INSTALL/bin/node" --version
"$NODE_INSTALL/bin/npm" --version
docker --version
docker compose version
nginx -v 2>&1
printf '%s\n' 'El instalador no crea usuarios, no elimina datos y no cambia la configuración de OpenVPN.'
printf '%s\n' 'Para usar Node.js en la sesión actual:'
printf '  export PATH="%s/bin:$PATH"\n' "$NODE_INSTALL"

