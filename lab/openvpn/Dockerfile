FROM debian:trixie-slim

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates easy-rsa iptables openvpn python3 \
    && rm -rf /var/lib/apt/lists/*

RUN install -d -m 0750 /etc/openvpn /var/lib/openvpn /exports \
    && chgrp nogroup /etc/openvpn \
    && chmod 0710 /etc/openvpn

COPY server.conf /etc/openvpn/server.conf.template
COPY entrypoint.sh /usr/local/sbin/openvpn-lab-entrypoint
COPY create-client.sh /usr/local/sbin/openvpn-lab-client-create
COPY revoke-client.sh /usr/local/sbin/openvpn-lab-client-revoke
COPY control_service.py /usr/local/sbin/openvpn-lab-control
COPY control_service.py /usr/local/lib/openvpn-manager/control_service.py
COPY auth-verify.py /usr/local/sbin/openvpn-lab-auth-verify

RUN chmod 0755 \
    /usr/local/sbin/openvpn-lab-entrypoint \
    /usr/local/sbin/openvpn-lab-client-create \
    /usr/local/sbin/openvpn-lab-client-revoke \
    /usr/local/sbin/openvpn-lab-control

RUN chmod 0755 /usr/local/sbin/openvpn-lab-auth-verify

EXPOSE 1195/udp

ENTRYPOINT ["/usr/local/sbin/openvpn-lab-entrypoint"]
