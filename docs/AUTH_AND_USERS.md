# Acceso y gestión de usuarios

La aplicación usa cuentas locales para entrar al portal de este servidor OpenVPN individual. Estas cuentas administran el portal; son independientes de los clientes VPN y de las credenciales de los perfiles `.ovpn`.

## Roles

| Rol | Permisos |
| --- | --- |
| Administrador | Gestionar usuarios y sus roles, restablecer contraseñas, activar o desactivar cuentas, cambiar la configuración del servidor y gestionar registros de clientes. |
| Operador | Consultar el estado y gestionar altas y bajas de clientes. No puede cambiar la configuración del servidor ni administrar cuentas. |
| Solo lectura | Consultar información sin crear ni modificar registros. |

El sistema impide desactivar o degradar al último administrador activo. Los cambios administrativos quedan en el registro de auditoría. Al cambiar una contraseña o desactivar una cuenta se revocan sus sesiones.

## Crear el primer administrador

Cuando todavía no existen cuentas, el portal muestra una pantalla de primer acceso. Desde ahí se eligen el usuario y una contraseña de al menos 12 caracteres, que debe confirmarse antes de crear la cuenta. No hay credenciales predeterminadas. El alta se permite una sola vez; al terminar, el portal inicia la sesión del administrador.

El asistente de alta está limitado al navegador local del entorno de desarrollo. No publiques los servidores de desarrollo en Internet; antes de un despliegue habrá que configurar HTTPS y endurecer el acceso inicial.

Como alternativa de mantenimiento local, sigue disponible el asistente de terminal en la carpeta backend: ejecuta .venv/bin/python -m app.create_admin.

## Sesiones

Las contraseñas se guardan mediante hash scrypt. Las sesiones duran ocho horas y usan cookies `HttpOnly`, `SameSite=Strict` y protección CSRF para las operaciones que modifican datos. La cookie `Secure` debe habilitarse al publicar el portal exclusivamente por HTTPS; HTTPS y la selección/gestión de certificados quedan pendientes antes de cualquier despliegue.

La primera cuenta se configura desde la pantalla web de primer acceso y queda cerrada después de crearla. El portal sigue siendo un entorno de desarrollo; no publiques sus servidores directamente en Internet.
