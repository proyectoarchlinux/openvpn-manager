# Validación previa a la publicación

Esta lista se completa en una instalación limpia de Debian 13. No marcar una función como validada solo porque compile o aparezca en la interfaz: comprobar el resultado real en el servidor y desde un cliente OpenVPN.

## Instalación inicial

- [ ] Instalar Debian 13 en una VM nueva y documentar CPU, memoria, disco, red y arquitectura.
- [ ] Ejecutar el instalador con valores personalizados de usuario administrador, protocolo, puerto y red VPN.
- [ ] Confirmar que el asistente termina correctamente, que los contenedores quedan saludables y que la web abre en la dirección configurada.
- [ ] Reiniciar Debian y confirmar que el portal y OpenVPN vuelven a arrancar sin intervención.
- [ ] Confirmar que los valores de la instalación aparecen en el panel y se aplicaron al listener real.

## Protección HTTPS

- [ ] Importar certificado, clave privada y cadena intermedia si la autoridad certificadora la requiere.
- [ ] Confirmar que el navegador presenta el certificado esperado y que la conexión se mantiene por HTTPS.
- [ ] Probar un certificado inválido y confirmar que el certificado activo se conserva y el panel informa el error.
- [ ] Verificar que la sección de certificados solo está disponible para administradores.
- [ ] Confirmar que claves privadas y contraseñas no aparecen en registros, auditoría ni respuestas de API.

## Configuración y perfiles VPN

- [ ] Cambiar protocolo, puerto y red VPN desde la configuración inicial; comprobar el listener publicado en Docker.
- [ ] Generar un cliente y verificar que el nombre descargado coincide con el nombre asignado.
- [ ] Descargar un perfil después de cambiar puerto, protocolo, DNS o rutas y comprobar que contiene los valores activos.
- [ ] Conectar desde la LAN y desde una red externa, usando el puerto publicado correspondiente.
- [ ] Comprobar DNS, acceso a las redes permitidas y salida a Internet según la política seleccionada.
- [ ] Probar TLS mínimo, cifrados y límites de conexión con clientes OpenVPN compatibles.

## Clientes, usuarios y auditoría

- [ ] Crear clientes con certificado solamente y con usuario y contraseña; conectar ambos perfiles.
- [ ] Revocar un cliente conectado; confirmar que se desconecta y que no puede volver a conectar.
- [ ] Confirmar que eliminar la ficha no reactiva ni borra por error el estado de revocación del certificado.
- [ ] Comprobar roles administrador, operador y consulta; un administrador no debe poder bloquear o eliminar su propia última cuenta administradora.
- [ ] Confirmar que altas, cambios, revocaciones, cambios de configuración y accesos aparecen en auditoría sin datos secretos.

## Estabilidad y empaquetado

- [ ] Verificar que perfiles y configuración permanecen tras reiniciar los contenedores y la VM.
- [ ] Probar errores de entrada frecuentes: puerto inválido, CIDR incorrecto, DNS inválido y certificado mal formado.
- [ ] Confirmar que los nombres y estados de contenedores se muestran por su función, sin mostrar nombres internos.
- [ ] Revisar volúmenes persistentes, comprobaciones de salud, permisos, secretos y política de reinicio del Compose de distribución.
- [ ] Documentar instalación, actualización, diagnóstico y recuperación antes de crear la imagen pública.
- [ ] Elegir y añadir la licencia antes de publicar el repositorio.
- [ ] Crear etiquetas de versión e imágenes reproducibles; publicar Docker Hub y GitHub después de cerrar las pruebas.

## Resultado

- Fecha y versión probada:
- Máquina y arquitectura:
- Certificado HTTPS probado:
- Puertos y redes VPN probados:
- Incidencias pendientes:
- Resultado: pendiente / aprobado:

## Estado de la revision - 2026-12-09

- Compilacion del panel: correcta (npm run build).
- El asistente ahora valida el nombre, las direcciones IPv4/DNS, la red VPN, DNS y rutas antes de empezar a instalar paquetes.
- El asistente se detiene si ya existe un sitio Nginx con el mismo nombre o si encuentra un par TLS incompleto.
- La documentacion de la API queda desactivada por defecto; se puede habilitar en desarrollo con OPENVPN_MANAGER_API_DOCS=true.
- La instalacion limpia de esta revision sigue pendiente; la prueba satisfactoria en .92 fue con una revision anterior.
- El Compose de distribucion ya usa nombres de imagen y contenedor genericos; algunos nombres internos de servicios, unidades y rutas conservan su compatibilidad historica. Los puertos HTTP/HTTPS ya se eligen en el asistente, pero faltan comprobarlos en una instalacion limpia junto con el certificado, la cadena intermedia y la recuperacion.
