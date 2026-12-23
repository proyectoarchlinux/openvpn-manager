FROM node:24-bookworm-slim AS frontend-build
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive \
    OPENVPN_MANAGER_DOCKER_MODE=1 \
    OPENVPN_MANAGER_DB_PATH=/data/openvpn_manager.sqlite3 \
    OPENVPN_LAB_EXPORTS_DIR=/exports \
    OPENVPN_LAB_CONTROL_SOCKET=/exports/control.sock \
    OPENVPN_COOKIE_SECURE=true \
    OPENVPN_MANAGER_TLS_CERTIFICATE=/data/tls/portal.crt \
    OPENVPN_MANAGER_TLS_KEY=/data/tls/portal.key \
    OPENVPN_MANAGER_SSL_BACKUP_ROOT=/data/ssl-backups \
    OPENVPN_MANAGER_SSL_LOCK_PATH=/data/ssl-apply.lock \
    OPENVPN_MANAGER_NGINX_CONFIG=/etc/nginx/nginx.conf \
    OPENVPN_MANAGER_INTERNAL_HTTPS_PORT=443

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       ca-certificates gettext-base nginx openssl python3 python3-venv supervisor \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 568 openvpn-manager \
    && useradd --uid 568 --gid 568 --home-dir /nonexistent --shell /usr/sbin/nologin openvpn-manager \
    && install -d -o openvpn-manager -g openvpn-manager /data /data/tls /data/ssl-backups /var/www/openvpn-manager /opt/openvpn-manager/backend

COPY backend/requirements.txt /opt/openvpn-manager/requirements.txt
RUN python3 -m venv /opt/openvpn-manager/venv \
    && /opt/openvpn-manager/venv/bin/pip install --no-cache-dir -r /opt/openvpn-manager/requirements.txt
COPY backend/app/ /opt/openvpn-manager/backend/app/
COPY --from=frontend-build /src/frontend/dist/ /var/www/openvpn-manager/
COPY deploy/scripts/openvpn-manager-ssl-apply /usr/local/sbin/openvpn-manager-ssl-apply
COPY deploy/docker/nginx.conf.template /usr/local/share/openvpn-manager/nginx.conf.template
COPY deploy/docker/supervisord.conf /etc/supervisor/conf.d/openvpn-manager.conf
COPY deploy/docker/portal-entrypoint.sh /usr/local/bin/openvpn-manager-container-entrypoint
COPY deploy/docker/bootstrap.py /opt/openvpn-manager/bootstrap.py
COPY deploy/docker/portal-healthcheck.py /usr/local/bin/openvpn-manager-healthcheck
COPY deploy/docker/tls-control.py /usr/local/bin/openvpn-manager-tls-control

RUN sed -i 's/\r$//' /usr/local/sbin/openvpn-manager-ssl-apply /usr/local/bin/openvpn-manager-container-entrypoint /usr/local/bin/openvpn-manager-healthcheck /usr/local/bin/openvpn-manager-tls-control \
    && chmod 0755 /usr/local/sbin/openvpn-manager-ssl-apply /usr/local/bin/openvpn-manager-container-entrypoint /usr/local/bin/openvpn-manager-healthcheck \
    && chmod 0755 /usr/local/bin/openvpn-manager-tls-control \
    && rm -f /etc/nginx/sites-enabled/default \
    && install -d -o openvpn-manager -g openvpn-manager /var/cache/nginx /var/lib/nginx \
    && install -d -o root -g openvpn-manager -m 0750 /run/openvpn-manager

WORKDIR /opt/openvpn-manager/backend
EXPOSE 80/tcp 443/tcp
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 CMD ["/usr/local/bin/openvpn-manager-healthcheck"]
ENTRYPOINT ["/usr/local/bin/openvpn-manager-container-entrypoint"]
