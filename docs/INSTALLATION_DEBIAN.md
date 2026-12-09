# Instalación en Debian 13

El asistente prepara una instalación individual de OpenVPN Manager en Debian 13. Mantiene el acceso de red y SSH existentes y solicita confirmación antes de instalar paquetes o cambiar servicios.

## Requisitos

- Debian 13 (trixie) de 64 bits, con conexión a Internet.
- Una cuenta Linux con permisos de sudo.
- El código del proyecto disponible en la máquina.

## Inicio

Desde la carpeta del proyecto, ejecuta el siguiente comando:

sudo bash deploy/scripts/install-openvpn-manager.sh

El asistente muestra tres pasos en la terminal:

1. Direccion publica o nombre DNS, interfaz de escucha, protocolo, puerto VPN, red VPN y puertos HTTP/HTTPS del portal.
2. DNS, rutas privadas, salida dividida o completa a Internet y método de autenticación.
3. Resumen para revisar y confirmar antes de hacer cambios.

Al confirmar, instala las dependencias de Debian, Docker Engine y Compose desde sus repositorios oficiales, Node.js LTS y las dependencias de la aplicación. Compila la web, configura HTTPS inicial, crea los servicios de inicio automático, prepara el contenedor OpenVPN y aplica la configuración de red seleccionada.

Cuando termina, abre https://IP-o-DNS-configurado:puerto-HTTPS/. El certificado HTTPS inicial es autofirmado; después se puede reemplazar desde la sección Configuración. La primera visita muestra la creación de la cuenta administradora. El asistente no crea contraseñas predeterminadas ni cambia reglas del router o del cortafuegos de la red.
