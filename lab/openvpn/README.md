# Laboratorio OpenVPN aislado

Este Compose levanta un servidor de pruebas separado de la API y de la VM anfitriona. Usa paquetes OpenVPN Community y Easy-RSA de Debian Trixie, crea su propia CA de laboratorio y guarda la PKI en un volumen Docker dedicado. No instala OpenVPN en Debian ni cambia la configuración del servidor de desarrollo.

El servicio solo se inicia al pedir explícitamente el perfil lab. La configuración de ejemplo limita el puerto UDP 1195 a 192.168.1.88; no se configura ningún reenvío en el router. Antes de iniciar, confirma que esa IP siga asignada a ens3 y que no haya otro servicio usando UDP 1195. El acceso a Docker requiere permisos administrativos; el usuario daniel actualmente no tiene permiso directo sobre el socket.

## Preparación

1. Copia .env.example a .env y confirma OPENVPN_LAB_BIND_ADDRESS y OPENVPN_LAB_REMOTE_HOST. Para que Windows alcance el servidor, usa la IP LAN de la VM. No uses la IP pública ni abras el puerto en el router.
2. Desde la raíz del proyecto, inicia el servicio con: sudo docker compose --project-directory lab/openvpn --profile lab -f lab/openvpn/compose.yaml up --build -d
3. Comprueba el estado con: sudo docker compose --project-directory lab/openvpn --profile lab -f lab/openvpn/compose.yaml ps
4. Crea un perfil de prueba con: sudo docker compose --project-directory lab/openvpn --profile lab -f lab/openvpn/compose.yaml exec openvpn-lab /usr/local/sbin/openvpn-lab-client-create windows-test. El archivo queda en lab/openvpn/exports/windows-test.ovpn con permisos solo para el usuario configurado en .env.
5. Importa ese perfil en OpenVPN Connect. Para una prueba desde Windows, transfiérelo de forma privada desde la VM; el archivo contiene la clave privada del cliente.
6. Revoca el perfil de prueba con: sudo docker compose --project-directory lab/openvpn --profile lab -f lab/openvpn/compose.yaml exec openvpn-lab /usr/local/sbin/openvpn-lab-client-revoke windows-test.

## Límites deliberados

- Esto solo prepara el laboratorio manual; aún no conecta el portal a Easy-RSA ni convierte sus registros SQLite en clientes VPN.
- La CA y las claves sin contraseña son exclusivamente para pruebas locales, nunca para producción.
- No se habilita túnel completo ni se anuncian redes de la LAN. El primer objetivo es verificar handshake y direccionamiento VPN básico.
- No montes el socket Docker del anfitrión dentro del portal. El próximo paso de aplicación será integrar el control mediante una interfaz limitada y auditable.
- La carpeta exports/ y el archivo .env se excluyen de Git porque contienen datos locales y perfiles con claves privadas.
