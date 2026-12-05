# OpenVPN Manager - hoja de ruta

## Objetivo de la primera version
Administrar un unico servidor OpenVPN desde una interfaz web: consultar su estado, crear y revocar certificados de clientes, descargar perfiles .ovpn y ver que clientes estan conectados. La primera entrega es local. El gestor central y las conexiones entre sedes quedan para despues.

## Estado actual
- Entorno de desarrollo preparado en Debian 13.
- Panel web inicial y API FastAPI con comprobacion de salud.
- Web y API ejecutandose en modo desarrollo por puertos locales reenviados por VS Code.
- OpenVPN y Easy-RSA no estan instalados ni configurados por la aplicacion.

## Estado y siguiente hito
- El contrato de clientes y perfiles esta documentado en CLIENT_API.md.
- La API local permite listar, crear y consultar registros de desarrollo, ver eventos de alta y guardar un borrador de configuracion.
- Ninguna de estas operaciones instala certificados ni modifica OpenVPN.
- Siguiente: preparar el ciclo de vida seguro del cliente, incluyendo auditoria, autenticacion administrativa y la diferencia entre revocar un certificado y purgar un registro.


## Fases
1. Base de la aplicacion: panel, API de salud y entorno local. Completada.
2. Diseno de seguridad, datos y API para clientes. Completada.
3. API de clientes con almacenamiento de desarrollo, listado, alta, detalle, eventos de alta y borrador de configuracion; sin operaciones VPN. En curso.
4. Adaptador limitado de OpenVPN y Easy-RSA en la VM de desarrollo.
5. Emision y revocacion de certificados, exportacion protegida de perfiles.
6. Estado del servidor y lista de clientes conectados.
7. Preparacion de instalacion: autenticacion, HTTPS y empaquetado para Debian; despues Docker y TrueNAS.
8. Futura ampliacion: gestor central y conexiones entre sedes.

## Limites de esta etapa
Sigue siendo un prototipo local. Durante este hito no instalar ni activar una VPN, abrir puertos, cambiar el cortafuegos ni exponer el panel a la red. Habilitar acciones reales solo despues de definir sus permisos y protecciones.

## Estrategia de producto

- Primera entrega funcional: gestionar un unico servidor OpenVPN independiente, sin panel maestro.
- Incluir el ciclo de vida de clientes: alta, baja o revocacion, estado, auditoria y descarga protegida del perfil .ovpn.
- Una baja del registro no sustituye la revocacion del certificado. Conservar evidencia de revocacion antes de permitir purgar un cliente.
- Dejar el administrador maestro y la gestion de varios servidores para una fase posterior.
- La integracion real se desarrollara primero en un laboratorio aislado. No activar una VPN de produccion ni exponer el panel durante esta fase.

## Requisitos para perfiles y autenticacion

- Permitir autenticacion por usuario y contrasena como opcion del servidor individual.
- Generar perfiles cliente con solicitud de credenciales; no incrustar contrasenas en el archivo .ovpn por defecto. La autenticacion tambien requiere configuracion y validacion en el servidor.
- Ofrecer opciones agrupadas y validadas para los parametros compatibles con la version elegida de OpenVPN, con vista previa del perfil antes de descargarlo.
- Reservar un modo avanzado para directivas permitidas y validadas; no aceptar configuracion arbitraria que pueda debilitar o romper el servicio.
- Proteger la descarga y registrar las altas, revocaciones y exportaciones de perfiles.


### Ciclo de vida de clientes en desarrollo

- Hecho: consulta de actividad de auditoría y baja de registros locales de desarrollo.
- Hecho: conservar el evento de baja y el historial de alta al retirar un registro de la lista.
- Límite: no se revocan certificados ni se modifica OpenVPN.
- Siguiente: autenticación y permisos administrativos antes de gestionar certificados o servidores reales; definir por separado revocación y purga de datos.

- Hecho: lista consultable de bajas recientes desde la interfaz.

## Acceso de administradores

- Hecho: inicio de sesión local, cierre de sesión y creación inicial del administrador desde SSH sin credenciales predeterminadas.
- Hecho: gestión de usuarios desde el portal con roles Administrador, Operador y Solo lectura; activación/desactivación, cambio de rol y restablecimiento de contraseña.
- Hecho: protección CSRF, sesiones con caducidad y registro de actividad administrativa.
- Pendiente: publicar el portal por HTTPS con certificado seleccionado del sistema o pegando certificado y clave privada, y activar cookies seguras.
- Pendiente: integrar la API de este servidor individual con un futuro panel maestro para registrar y administrar servidores hijos.
- Pendiente: completar la gestión real de OpenVPN: certificados, revocación, perfiles `.ovpn` descargables y parámetros de autenticación y conexión.

## Asistente web de primera instalación

- Pendiente: mostrar un asistente web solo en el primer arranque, antes de crear la cuenta inicial de administración.
- Guiar la instalación del servidor individual y permitir configurar los parámetros iniciales, incluido el acceso a SQL y sus credenciales; validar la conexión y mostrar un resumen antes de guardar.
- No usar credenciales predeterminadas. Guardar los secretos con permisos adecuados y cerrar el asistente al completar la instalación.
- Preparar HTTPS, certificados y cookies seguras antes de publicar el instalador fuera del entorno local.


- Hecho: la ficha del cliente resume los parametros de conexion guardados y explica por que aun no se puede descargar un perfil.
- Siguiente: preparar el adaptador OpenVPN/Easy-RSA en una VM de laboratorio aislada y probar altas, revocacion y exportacion antes de habilitar perfiles reales.

- Preparación: laboratorio aislado en Compose con OpenVPN Community y Easy-RSA de Debian; pendiente arrancarlo con permisos administrativos y comprobar conexión desde Windows.
- Siguiente: integrar emisión, revocación y descarga de perfiles con la API mediante una interfaz limitada; mantener los registros de desarrollo separados.
