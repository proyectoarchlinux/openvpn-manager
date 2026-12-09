# Hoja de ruta

## Servidor individual de laboratorio

- Hecho: el portal guarda la configuración del servidor y valida dirección, puerto, red, DNS, rutas y método de autenticación.
- Hecho: la integración de laboratorio usa OpenVPN Community y Easy-RSA en Compose, aislada del resto del sistema.
- Hecho: alta de clientes, emisión y descarga de perfiles, autenticación opcional con usuario y contraseña, revocación y desconexión de clientes revocados.
- Hecho: aplicación de DNS, rutas y salida por Internet a perfiles nuevos; el usuario confirmó navegación mediante el perfil de prueba.
- Hecho: el contenedor auxiliar del laboratorio se reinicia automáticamente con Docker.
- Hecho: el laboratorio informa el listener, protocolo, red y clientes conectados desde el estado real de OpenVPN.
- Hecho en código: puerto, protocolo y red del laboratorio son configurables; el portal compara el borrador con el listener activo, avisa del corte de conexiones y pide confirmación si hay sesiones.
- Hecho en código: una unidad de sistema acotada recrea solo el contenedor VPN del laboratorio, comprueba salud y puerto publicado e intenta restaurar el listener anterior si falla.
- Pendiente en la VM: instalar y revisar como administrador la unidad root, su archivo de entorno protegido y la regla sudo limitada. Hasta entonces, el portal permite preparar y guardar el borrador, pero bloqueará la aplicación de cambios de listener.
- Hecho en código: los perfiles nuevos toman el puerto y protocolo del listener real. Al descargar un perfil ya emitido, se actualizan el destino, puerto, protocolo, DNS, rutas y salida por Internet con la política activa, preservando sus certificados y autenticación.
- Pendiente en la VM .90: desplegar esta revisión y comprobar la descarga de un perfil existente después de cambiar el listener o la política.
- Hecho en este paso: la pantalla avisa del reinicio y de los posibles valores antiguos en perfiles ya emitidos.

## Estado y siguiente paso

- Hecho: puente privilegiado instalado y probado desde el panel. El laboratorio cambio UDP 1195 a 1196 y volvio a UDP 1195; OpenVPN quedo saludable, sin clientes conectados, y la VPN domestica UDP 1194 siguio intacta.
- Siguiente: desplegar esta revisión en la VM .90 y validar la descarga de un perfil existente con un listener y una política modificados.

## Después

- Completar la configuración del portal HTTPS con certificado seleccionado o certificado y clave pegados, con manejo seguro de secretos.
- Preparar el asistente de primera instalación sin credenciales predeterminadas.
- Empaquetar el servidor individual para despliegue; abordar TrueNAS cuando se trabaje ese destino.
- Diseñar la API de registro y gestión de servidores hijos.
