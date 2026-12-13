# OpenVPN Manager

Portal web autohospedado para administrar un servidor OpenVPN individual. Incluye una interfaz web, una API y servicios gestionados con Docker y systemd.

## Capturas del portal

Vista principal de OpenVPN Manager:

![Resumen del portal](docs/screenshots/resumen.png)

<details>
<summary>Ver las demás pantallas</summary>

### Servidor VPN

![Configuración y estado del servidor VPN](docs/screenshots/servidor-vpn.png)

### Clientes

![Gestión de clientes y perfiles](docs/screenshots/clientes.png)

### Configuración

![Configuración del certificado HTTPS](docs/screenshots/configuracion.png)

### Auditoría

![Historial de auditoría](docs/screenshots/auditoria.png)

### Usuarios

![Gestión de usuarios administradores](docs/screenshots/usuarios.png)

</details>

## Instalación nueva en Debian 13

El asistente de instalación prepara el servidor completo. No necesitas instalar Docker, Node.js, Python ni OpenVPN por separado: el asistente instala sus dependencias, compila la aplicación y arranca los servicios.

### Requisitos

- Debian 13 (trixie), arquitectura amd64 o arm64, con systemd y conexión a Internet.
- Una cuenta Linux normal con permisos de `sudo`.
- Acceso a este repositorio. Si es privado, inicia sesión en GitHub antes de clonarlo.
- Una instalación limpia: el instalador se detiene si encuentra una configuración previa de Nginx o una base de datos de OpenVPN Manager.

### 1. Preparar Git y sudo

En una instalación mínima, entra como `root` e instala Git y sudo si todavía no están disponibles:

```sh
apt-get update
apt-get install -y git sudo
```

Asegúrate de que tu cuenta Linux habitual tiene permisos de `sudo` y vuelve a iniciar sesión si acabas de concedérselos.

### 2. Descargar el proyecto

Desde la cuenta Linux habitual, clona el repositorio en su carpeta personal:

```sh
git clone https://github.com/proyectoarchlinux/openvpn-manager.git
cd openvpn-manager
```

### 3. Ejecutar el asistente

```sh
sudo bash deploy/scripts/install-openvpn-manager.sh
```

El asistente presenta tres pasos y permite revisar los valores antes de modificar el sistema:

1. Nombre del servidor, dirección pública o DNS, interfaz de escucha, protocolo y puerto VPN, red VPN y puertos HTTP/HTTPS del panel.
2. DNS, redes privadas accesibles, salida dividida o completa a Internet y método de autenticación.
3. Resumen final para confirmar o cancelar.

Al confirmar, instala las dependencias desde sus repositorios oficiales, Docker Engine y Compose, Node.js LTS y las dependencias de la aplicación. Después compila la web, prepara HTTPS inicial, crea los servicios de arranque automático, configura el contenedor OpenVPN y aplica los valores elegidos.

Al finalizar, abre la dirección HTTPS que mostró el asistente. El certificado inicial es autofirmado; puedes instalar el certificado de tu organización desde **Configuración**. En la primera visita se crea la cuenta administradora: no hay una contraseña predeterminada.

### Red y puertos

El instalador configura los servicios de la máquina, pero no cambia el router ni las reglas de red externas. Para conexiones desde Internet, configura en tu router o cortafuegos el reenvío del puerto y protocolo VPN elegidos. Los puertos web HTTP/HTTPS también deben ser accesibles para quienes administren el panel. Comprueba que los puertos escogidos estén libres antes de confirmar.

El instalador no sustituye configuraciones personalizadas de Nginx ni reutiliza una base de datos existente. Está destinado a una primera instalación limpia, no a actualizar una instalación ya activa.

## Conexión con OpenVPN Manager Master

Cada instalación individual puede enlazarse a un OpenVPN Manager Master compatible desde **Conexión Master**. Esta opción solo está disponible para administradores.

1. Introduce el nombre de la sede y la URL HTTPS del Master, activa la conexión y guarda.
2. Genera los datos de emparejamiento y copia el bloque que aparece. El token secreto solo se muestra una vez; impórtalo en el Master y guárdalo de forma segura.
3. El servidor individual inicia las conexiones HTTPS hacia el Master. No necesita abrir un puerto de administración entrante y el servicio VPN local sigue funcionando si el Master deja de estar disponible.

El certificado HTTPS del Master debe ser de confianza para el servidor individual. Para una autoridad certificadora privada, se puede indicar su certificado de CA al servicio mediante `OPENVPN_MASTER_CA_FILE`. Si se pierde el token, revoca la credencial y crea un emparejamiento nuevo.

## Desarrollo

Para preparar únicamente las herramientas del anfitrión Debian 13 sin instalar el portal, ejecuta:

```sh
sudo bash deploy/scripts/install-debian-dependencies.sh
```

Después consulta la [guía de dependencias de Debian](docs/DEBIAN_DEPENDENCIES.md). Para instalar el portal completo en una máquina nueva, utiliza el asistente descrito arriba.

### Ejecutar API e interfaz en modo desarrollo

API, desde la raíz del proyecto:

```sh
cd backend
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

En otra terminal:

```sh
cd frontend
npm install
npm run dev
```

La interfaz de desarrollo escucha en `127.0.0.1:5173` y reenvía `/api` a la API del puerto `8000`.

## Estructura

- `backend/`: API FastAPI y lógica de gestión.
- `frontend/`: interfaz React, TypeScript y Vite.
- `deploy/`: instaladores y configuración de servicios.
- `docs/`: guías y notas del proyecto.

## Licencia

OpenVPN Manager se distribuye bajo la GNU Affero General Public License, versión 3, solo (AGPL-3.0-only). Consulta [LICENSE](LICENSE). Las dependencias y demás componentes de terceros mantienen sus propias licencias y avisos.
