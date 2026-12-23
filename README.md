# OpenVPN Manager

Portal autohospedado para administrar un servidor OpenVPN individual. Permite gestionar clientes y perfiles, conexiones, configuración HTTPS, usuarios y auditoría.

Versión **0.2.0**. OpenVPN Master Connect se desarrolla por separado.

## Instalación en Debian 13

Copia o clona el proyecto dentro de la carpeta personal de tu usuario habitual. Desde la raíz del proyecto ejecuta

```sh
sudo bash deploy/scripts/prepare-web-install.sh
```

El preparador instala las dependencias necesarias y arranca los servicios. Abre la dirección HTTPS que muestra al terminar y completa el asistente web con la cuenta administradora y los valores de la VPN. El código de instalación de un solo uso se muestra al finalizar el preparador. Cópialo al crear el administrador. El certificado inicial es autofirmado. Puedes sustituirlo desde Configuración.

Se requieren Debian 13 con systemd, acceso a Internet, sudo y un dispositivo /dev/net/tun disponible. El preparador usa por defecto los puertos web 80 y 443. Para cambiarlos antes de instalar, define HTTP_PORT y HTTPS_PORT al ejecutar el script con sudo env.

El servicio se inicia con el sistema. La instalación inicial está pensada para una máquina limpia y no migra datos de instalaciones anteriores. El script se detiene si detecta una instalación existente.

## Docker Compose

Consulta [la guía de Docker](deploy/docker/README.md) para configurar los puertos, la red y los volúmenes persistentes. Se necesitan Docker Compose, /dev/net/tun y el permiso NET_ADMIN para OpenVPN.

## TrueNAS

La definición del formulario y las plantillas están en [deploy/truenas/catalog/openvpn-manager](deploy/truenas/catalog/openvpn-manager). La disponibilidad en el catálogo oficial depende de la revisión de TrueNAS.

## Seguridad

Configura el administrador desde una red de confianza antes de exponer el portal. Conserva una copia segura de la base de datos y de la PKI. Los perfiles contienen claves privadas. No publiques archivos .env, claves, certificados ni perfiles generados.

## Versiones y licencia

Consulta las [versiones publicadas](https://github.com/proyectoarchlinux/openvpn-manager/releases). La licencia es [AGPL-3.0](LICENSE).
