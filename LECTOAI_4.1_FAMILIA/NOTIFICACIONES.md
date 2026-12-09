# LECTOAI 4.1 — Avisos para la familia

## Uso en el panel

1. Abre LECTOAI FAMILIA e inicia sesión como adulto.
2. Pulsa la campana **Avisos** en el menú o **Ver notificaciones** en la cabecera del panel.
3. En Preferencias por estudiante, selecciona el intervalo de inactividad (1, 3, 5 o 7 días). Por defecto son 3 días, con avisos web activos y correo desactivado.
4. Marca o desmarca logros, sugerencias de refuerzo y resumen semanal. Pulsa Guardar preferencias.
5. Los avisos se guardan en SQLite; puedes marcarlos como leídos de forma individual o todos juntos. Actualizar avisos refresca la bandeja.

## Reglas

- Inactividad: una sola alerta por período sin práctica, desde el último inicio, respuesta o finalización de actividad (o fecha de registro si nunca practicó). Una nueva actividad inicia otro período. No se penaliza al niño.
- Logros: un aviso por mundo cuyos tres niveles se completaron.
- Refuerzo: máximo una sugerencia por estudiante y semana (domingo a sábado), cuando una habilidad tenga al menos dos sesiones completadas en los últimos 7 días y menos del 70% de aciertos o al menos tres pistas/reintentos. Regla orientativa del MVP, no diagnóstico.
- Resumen: desde el domingo a las 00:00 hora de Bolivia, resume los siete días anteriores. Si se inicia el servidor más tarde, recupera el último resumen semanal aplicable, no todas las semanas pasadas.
- Las comprobaciones se ejecutan cada minuto mientras el servidor esté funcionando y al consultar el panel. Los avisos no dependen de que el niño esté conectado. La campana se actualiza cada 45 segundos si el adulto tiene el sistema abierto.
- El historial muestra los últimos 100 avisos; el contador incluye todos los no leídos. Los avisos previos se conservan al cambiar preferencias. Al borrar un perfil, se borran sus avisos y preferencias.

## Correo opcional (SMTP)

Sin configuración, el sistema funciona con la bandeja web. Para enviar correos reales se necesita una cuenta remitente de un proveedor SMTP con TLS. El destinatario es el correo de la cuenta familiar. El adulto debe activar expresamente Recibir también por correo en cada perfil y guardar. Solo se encolan avisos nuevos generados con SMTP configurado y consentimiento activo. No se envían retrospectivamente los avisos antiguos. Los mensajes son genéricos, sin nombres de menores ni resultados.

En Windows, abre PowerShell en la carpeta del proyecto y define las variables de entorno (ejemplo: sustituye los valores con los de tu proveedor; no compartas tu contraseña):

```powershell
$env:LECTOAI_SMTP_HOST = 'smtp.tu-proveedor.example'
$env:LECTOAI_SMTP_PORT = '587'
$env:LECTOAI_SMTP_MODE = 'starttls'
$env:LECTOAI_SMTP_FROM = 'avisos@tu-dominio.example'
$env:LECTOAI_SMTP_USER = 'avisos@tu-dominio.example'
$cred = Get-Credential -UserName $env:LECTOAI_SMTP_USER -Message 'Credencial SMTP del remitente'
$env:LECTOAI_SMTP_PASSWORD = $cred.GetNetworkCredential().Password
py -3 server.py
```

Para SMTP SSL directo, usa `ssl` y el puerto 465 si corresponde a tu proveedor. Si no tienes `py`, usa `python server.py`. La configuración se aplica al proceso iniciado en esa consola; no se guardan credenciales en SQLite ni en el ZIP. La bandeja indica si hay configuración, si el mensaje está pendiente, enviado al servidor SMTP o si falló. Un envío fallido no se reintenta automáticamente en esta versión, para evitar duplicados; tampoco se garantiza llegada a la bandeja de entrada. El flujo SMTP fue comprobado con un remitente simulado, no con credenciales reales.

**Servidor apagado:** no habrá comprobaciones ni correos mientras esté apagado. Al encenderlo se revisan las condiciones actuales. Para operar 24/7 será necesario alojarlo de forma segura, con HTTPS, protección de perfiles infantiles, consentimiento y revisión de privacidad. El acceso infantil por nombre solo es apto para el MVP local. No se incluye WhatsApp ni push del celular.

## Archivos de código

- `notifications.py`: reglas, tablas, preferencias, bandeja y SMTP.
- `server.py`: rutas privadas y tarea periódica.
- `index.html`: `notificationsView()`, `loadNotices()`, `saveNoticePrefs()`, campana y estilos.
- `tests/test_api.py`: pruebas automatizadas.
