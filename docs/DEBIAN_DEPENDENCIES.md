# Dependencias para Debian 13

Ejecuta el instalador desde la carpeta del proyecto con permisos de administrador:

sudo ./deploy/scripts/install-debian-dependencies.sh

Prepara herramientas de Python y compilación, Nginx, Docker Engine y Compose desde el repositorio oficial de Docker, y Node.js LTS desde la distribución oficial de Node.js, verificando SHA-256. Se puede volver a ejecutar sin borrar datos ni contenedores.

OpenVPN se ejecuta en el contenedor del laboratorio; el paquete OpenVPN no se instala en el anfitrión. El asistente web se completa después de instalar y arrancar la aplicación. Este paso tampoco crea la primera cuenta, configura los puertos del router ni reemplaza certificados HTTPS.

El instalador requiere Debian 13, systemd y privilegios de administrador. Si encuentra los paquetes Docker de Debian u otra instalación de contenedores que podría entrar en conflicto, se detiene sin desinstalar nada.

