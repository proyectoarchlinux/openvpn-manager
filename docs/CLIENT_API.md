# Contrato de clientes y perfiles

## Alcance de desarrollo

La API actual usa SQLite local. Los registros creados en esta fase son datos de desarrollo: no representan certificados emitidos y no ejecutan OpenVPN ni Easy-RSA. El borrador de configuracion del servidor tampoco se aplica al sistema.

## Modelo actual

- ClientCreate: nombre descriptivo (1 a 64 caracteres).
- ClientRecord: id UUID, name, state, mode y created_at UTC.
- state=registered solo confirma que existe un registro local.
- mode=development identifica los registros de laboratorio.

## API disponible

- GET /api/clients: lista los registros locales.
- POST /api/clients: crea un registro local; no genera claves ni certificados.
- GET /api/clients/{client_id}: consulta un registro por UUID. Devuelve 404 si no existe; FastAPI rechaza UUID invalidos con 422.
- GET /api/clients/{client_id}/events: consulta hasta 50 eventos locales, del mas reciente al mas antiguo.
- GET /api/server/config: consulta el borrador local.
- PUT /api/server/config: guarda el borrador local, sin cambiar servicios ni archivos del sistema.
- GET /api/health: comprueba que la API responde.

Las altas nuevas generan un evento client.registered con actor development. Los clientes existentes no se modifican ni reciben eventos retroactivos. Los errores de validacion se devuelven como 422; un nombre duplicado como 409; un identificador inexistente como 404. Los mensajes no deben incluir rutas privadas, claves ni contrasenas.

## Ciclo de vida real, pendiente

Cuando exista integracion con Easy-RSA, el estado debe distinguir claramente entre registro, certificado emitido, revocacion solicitada y certificado revocado. La interfaz nunca debe mostrar un registro como revocado hasta verificar que su certificado figura en la CRL activa.

La revocacion sera una operacion explicita, auditada e idempotente. La purga del registro se bloqueara hasta conservar evidencia verificable de revocacion. No se usara una operacion de borrado que elimine directamente un cliente o su evidencia.

La futura descarga de perfil requerira una sesion administrativa autenticada, comprobara que el certificado no esta revocado y registrara la exportacion. No se pondran tokens en la URL.

## Autenticacion y perfiles

La opcion certificate_and_password del borrador expresa una intencion de configuracion; por si sola no activa autenticacion en OpenVPN. Antes de emitir perfiles, el servidor debe tener un metodo de autenticacion compatible y probado.

Con autenticacion de usuario y contrasena, el perfil cliente solicitara las credenciales al conectar. No se incrustara la contrasena en el archivo .ovpn ni se almacenara en texto claro. Los secretos del servidor y claves privadas se guardaran fuera del repositorio, con permisos restrictivos y acceso limitado al servicio.

Las opciones de perfil se ofreceran en grupos validados contra la version elegida de OpenVPN. El modo avanzado aceptara solo directivas permitidas; no se concatenara texto arbitrario en configuraciones del servidor o del cliente.

## Seguridad requerida antes de operar OpenVPN

- Autenticar y autorizar al administrador antes de crear, revocar o exportar certificados.
- Mantener claves, certificados de autoridad, CRL y perfiles fuera del repositorio.
- Aplicar permisos de sistema restrictivos a directorios y archivos sensibles.
- Registrar altas, revocaciones y exportaciones sin guardar contrasenas, claves privadas ni contenido completo de perfiles en el log.
- Validar y mostrar una vista previa del perfil antes de permitir su descarga.
- Mantener las operaciones reales deshabilitadas hasta probarlas en el laboratorio aislado.


## Eliminar un registro de desarrollo

DELETE /api/clients/{client_id} elimina el registro solo si su modo es development. Devuelve el evento client.deleted que se acaba de guardar en la auditoría.

La baja y la eliminación del registro ocurren dentro de una transacción. El evento guarda el identificador, nombre, fecha y actor; permanece consultable mediante GET /api/clients/{client_id}/events aunque el registro ya no aparezca en la lista. Los eventos de alta ya existentes no se modifican.

Respuestas: 404 si el registro no existe y 409 si no es un registro de desarrollo. Esta operación solo cambia los datos locales de la aplicación: no revoca certificados, no modifica archivos .ovpn y no ejecuta acciones de OpenVPN. Mantener el servicio de desarrollo limitado a la red local; la autenticación administrativa es un requisito previo para permitir gestión real.


## Consultar las bajas recientes

GET /api/client-deletions devuelve hasta 50 bajas de desarrollo, de la más reciente a la más antigua. Se conserva el nombre, identificador, actor y fecha de cada operación para que el historial siga visible tras quitar el registro de la lista.


## Vista previa del perfil

GET /api/clients/{client_id}/profile-preview devuelve los parametros efectivos guardados para el servidor individual (direccion, transporte, autenticacion, DNS y rutas) y los requisitos que faltan. Es solo una vista previa: no genera un archivo .ovpn, no emite certificados y no contiene contrasenas. La descarga se habilitara cuando el adaptador OpenVPN/Easy-RSA y la emision protegida esten implementados en el entorno de laboratorio.
