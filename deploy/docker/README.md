# Docker Compose

El despliegue consta de tres servicios: portal (interfaz y API), OpenVPN y un controlador aislado que administra certificados y perfiles. SQLite, la PKI y los perfiles se guardan en volúmenes persistentes.

## Requisitos

- Docker Engine y el complemento Docker Compose.
- `/dev/net/tun` disponible en el anfitrión.
- Permiso `NET_ADMIN` para el contenedor OpenVPN.
- Un puerto HTTPS para el panel y un puerto UDP o TCP para OpenVPN.

El despliegue no monta el socket Docker del anfitrión. El panel consulta la salud de OpenVPN mediante el socket Unix privado del controlador.

## Primera instalación desde el repositorio

1. Copia `.env.example` como `.env` en este directorio.
2. Define una IP pública o nombre DNS en `OPENVPN_MANAGER_PUBLIC_HOST`, el puerto y protocolo VPN, y la red VPN.
3. Opcionalmente define juntos `OPENVPN_MANAGER_BOOTSTRAP_ADMIN_USERNAME` y `OPENVPN_MANAGER_BOOTSTRAP_ADMIN_PASSWORD`. Si los dejas vacíos, la primera visita mostrará el asistente web.
4. Comprueba que los puertos escogidos están libres y publica en el router el puerto VPN si se accederá desde Internet.

Desde la raíz del repositorio:

```sh
docker compose --project-directory deploy/docker --env-file deploy/docker/.env -f deploy/docker/compose.yaml up -d --build
```

El portal escucha por HTTPS en el puerto indicado por `HTTPS_PORT`. Si no se aporta un certificado, arranca con uno autofirmado; un administrador puede instalar el definitivo desde Configuración. El puerto HTTP solo redirige a HTTPS.

## Cambios posteriores

Los valores de DNS, rutas y salida de Internet se pueden gestionar en el panel. El puerto, protocolo y red de escucha forman parte de la configuración de los contenedores: para cambiarlos, modifica sus variables en `.env` y recrea la aplicación. La recreación desconecta a los clientes activos.

Los datos persisten al actualizar o recrear los contenedores. Para borrar también los datos se deben eliminar explícitamente los volúmenes `portal_data`, `openvpn_pki` y `openvpn_exports`; no uses `docker compose down -v` salvo que quieras eliminar usuarios, auditoría, certificados y perfiles.

## TrueNAS

Este Compose sirve como base para probar la aplicación como Custom App. La entrada en el catálogo oficial es un paquete aparte con formulario, metadatos y plantilla de Compose; requiere publicar las imágenes y superar la revisión del catálogo.
