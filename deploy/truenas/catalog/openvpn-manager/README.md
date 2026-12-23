# OpenVPN Manager

OpenVPN Manager provides a web portal for managing one OpenVPN server, administrator accounts, client certificates, downloadable .ovpn profiles and audit history.

The TrueNAS installer form creates the first portal administrator and configures the public VPN address, web and VPN ports, VPN subnet and initial client policy. Portal data, the VPN PKI and generated profiles are stored in separate TrueNAS-managed datasets.

The VPN service requires /dev/net/tun and the NET_ADMIN capability. It applies forwarding and NAT inside its container network namespace. The portal does not mount or access the host Docker socket.

After installation, open the HTTPS portal shown in TrueNAS Apps. The initial certificate is self-signed; an administrator can replace it from the portal's Settings page.

For general Docker Compose installation and upgrade notes, see the project repository README.
