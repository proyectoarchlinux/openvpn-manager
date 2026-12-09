# Reconfiguración segura del listener del laboratorio

El portal puede preparar y validar un puerto/protocolo y una red VPN. Para aplicar cambios, el backend solicita una unidad systemd allow-listed que solo recrea el contenedor openvpn-manager-lab mediante un Compose root-owned. El backend no recibe acceso al socket Docker ni al grupo docker.

La unidad recrea el contenedor del laboratorio, por lo que desconecta clientes conectados. La API exige confirm_disconnect si hay clientes activos. openvpn-manager-lab-control y el servicio web no se recrean. El helper conserva el listener anterior si el contenedor nuevo no queda saludable. Los perfiles .ovpn ya emitidos se mantienen como estaban; el portal aún no los actualiza en bloque, así que un cambio de puerto, protocolo o red puede dejar parámetros antiguos en esos archivos.

## Instalación del puente privilegiado

Los archivos están preparados para revisión. La instalación requiere permisos de administrador porque agrega una regla sudo limitada y una unidad systemd root-owned. Usa el usuario y las rutas reales de este host antes de aplicarlo:

1. Copia deploy/openvpn-manager-lab-compose.yaml como /etc/openvpn-manager/lab-compose.yaml, propietario root:root, modo 0644.
2. Crea /etc/openvpn-manager/lab.env, propietario root:root, modo 0600, con solo estas cuatro entradas, tomadas del .env real: OPENVPN_LAB_BIND_ADDRESS, OPENVPN_LAB_REMOTE_HOST, OPENVPN_LAB_HOST_UID y OPENVPN_LAB_HOST_GID. No copies secretos.
3. Copia scripts/openvpn-manager-lab-reconfigure.py como /usr/local/libexec/openvpn-manager-lab-reconfigure, propietario root:root, modo 0755.
4. Copia deploy/systemd/openvpn-manager-lab-reconfigure.service a /etc/systemd/system/ y deploy/tmpfiles.d/openvpn-manager-lab.conf a /etc/tmpfiles.d/, ambos root:root y modo 0644.
5. Revisa deploy/sudoers.d/openvpn-manager-lab, ajusta daniel si el servicio web usa otro usuario, instálalo en /etc/sudoers.d/ con modo 0440 y valida con visudo -cf.
6. Ejecuta systemd-tmpfiles --create, systemctl daemon-reload y construye openvpn-openvpn-lab:latest desde el Compose de desarrollo antes de probar la reconfiguración.

La instalación por sí sola no cambia el puerto ni la red actuales. El primer cambio debe probarse con los valores existentes, UDP 1195 y 10.77.0.0/24. El puerto doméstico UDP 1194 queda fuera de esta guía.


## Arranque tras reinicio

El instalador `deploy/scripts/install-openvpn-manager-lab-reconfigure` tambien instala y habilita `openvpn-manager-lab.service`. La unidad espera a `network-online.target` y comprueba que la direccion de enlace configurada este asignada a una interfaz antes de ejecutar Compose. Esto evita que Docker intente publicar el puerto UDP antes de que DHCP entregue la IP. En cada arranque se usa la configuracion protegida de `/etc/openvpn-manager/lab.env` y el volumen PKI existente.
