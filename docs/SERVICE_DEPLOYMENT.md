# Portal as a Debian service

## Services and ports

- Nginx serves the built web interface on HTTPS TCP 443. HTTP TCP 80 redirects to HTTPS.
- FastAPI runs as the `daniel` account on `127.0.0.1:8000`; it is not exposed directly to the network.
- The OpenVPN laboratory remains a separate Docker service on UDP 1195. This deployment does not change it.
- SQLite stays at `backend/data/openvpn_manager_dev.sqlite3`.

The current certificate is self-signed for this development VM. The browser will show a certificate warning until it is trusted or replaced by a trusted certificate. Do not forward the portal ports from the router to the public internet while using this temporary certificate.

## Install paths on this VM

- API unit: `/etc/systemd/system/openvpn-manager.service`
- Nginx site: `/etc/nginx/conf.d/openvpn-manager.conf`
- Web files: `/var/www/openvpn-manager`
- Temporary certificate: `/etc/ssl/certs/openvpn-manager-dev.crt`
- Temporary private key: `/etc/ssl/private/openvpn-manager-dev.key`

## Service controls

```sh
sudo systemctl status openvpn-manager nginx
sudo systemctl restart openvpn-manager
sudo systemctl reload nginx
sudo journalctl -u openvpn-manager -n 100 --no-pager
```

To publish frontend changes, run `npm run build` in `frontend`, copy the contents of `frontend/dist/` into `/var/www/openvpn-manager/`, then reload Nginx. Restart the API only when backend code changes.

When replacing the certificate, install the certificate and matching private key at the paths used by the Nginx configuration, keep the private key readable only by root, and run `sudo nginx -t` followed by `sudo systemctl reload nginx`.
