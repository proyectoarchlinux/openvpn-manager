# OpenVPN Manager

Portal web autohospedado para administrar una instancia individual de OpenVPN. Incluye una interfaz React/TypeScript, una API FastAPI y servicios en contenedores Docker.

## Funciones implementadas

- Asistente de instalación inicial y creación segura de la primera cuenta administradora.
- Configuración del listener VPN: protocolo, puerto, red privada, DNS, rutas y salida a Internet.
- Alta y revocación de clientes con certificados individuales y descarga de perfiles .ovpn.
- Autenticación por certificado y opción de usuario y contraseña por cliente.
- Parámetros de perfil, como versión TLS, cifrados y tiempos de conexión.
- Gestión de usuarios administradores, operadores y consulta, con registro de auditoría.
- Gestión del certificado HTTPS del panel y visualización del estado del servicio y clientes conectados.

## Estado del proyecto

Las funciones principales se han probado en una máquina virtual Debian 13, incluida la conexión VPN y la actualización de perfiles al cambiar los parámetros del servidor. El siguiente hito es validar otra instalación limpia, con especial atención al asistente, la persistencia tras reiniciar y la importación de certificados HTTPS.

Aún no se considera una versión de producción publicada. La imagen Docker de distribución, la publicación en Docker Hub y el lanzamiento del repositorio público se prepararán después de superar la validación en una instalación limpia.

## Preparar Debian 13

Antes de desplegar el portal desde el código fuente, instala las dependencias del anfitrión con `sudo ./deploy/scripts/install-debian-dependencies.sh`. El proceso prepara Python, Nginx, Docker Engine y Compose, y Node.js LTS. Consulta [la guía de dependencias](docs/DEBIAN_DEPENDENCIES.md).

## Requisitos

- Debian 13 o compatible
- Python 3 con soporte para entornos virtuales
- Node.js 20.19+ o 22.12+

## Iniciar la API

    cd backend
    python3 -m venv .venv
    . .venv/bin/activate
    pip install -r requirements.txt
    uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

La documentación interactiva de desarrollo estará en http://127.0.0.1:8000/docs.

## Iniciar la interfaz

En otra terminal, desde la raíz del repositorio:

    cd frontend
    npm install
    npm run dev

Vite escucha en 127.0.0.1:5173 y reenvía las peticiones /api a la API local en el puerto 8000.

## Estructura

- backend/app/: API FastAPI.
- frontend/: interfaz React con TypeScript y Vite.
- docs/: documentación del proyecto.
- scripts/: utilidades de desarrollo.

## Licencia

El código original de OpenVPN Manager se ofrece bajo la GNU Affero General Public License, versión 3 (AGPL-3.0-only). Consulta el texto completo en [LICENSE](LICENSE). Si se ofrece una versión modificada a través de una red, la AGPL exige ofrecer a sus usuarios el código fuente correspondiente.

Las dependencias y demás componentes de terceros conservan sus propias licencias y avisos, que deben respetarse por separado.
