# API de LECTOAI 4.0

Base URL local: `http://127.0.0.1:8000`

Las rutas de modificación (`POST`, `DELETE`, etc.) requieren `X-CSRF-Token`, igual al valor de la cookie `lectoai_csrf`. Los errores JSON siguen el formato `{"error":{"code":"...","message":"..."}}`.

## Público

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/health` | Estado del servidor |
| GET | `/api/csrf` | Obtiene cookie y token CSRF |
| GET | `/api/activities` | Catálogo de habilidades y niveles |
| POST | `/api/auth/register` | Crea cuenta de padre/tutor |
| POST | `/api/auth/login` | Inicia sesión de padre/tutor |
| POST | `/api/student/login` | Acceso infantil por nombre |
| POST | `/api/auth/logout` | Cierra la sesión |
| GET | `/api/me` | Devuelve rol y perfil de la sesión |

## Acceso infantil por nombre

`POST /api/student/login`

```json
{"name": "Sofi"}
```

- El nombre se compara sin distinguir mayúsculas, tildes ni espacios repetidos.
- Si no existe el nombre, devuelve `401`.
- Si coincide con más de un perfil, devuelve `409` y solicita que el adulto agregue apellido o apodo.
- No se necesita PIN ni código.

## Solo padre/tutor (`role=parent`)

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/children` | Lista los perfiles de la cuenta |
| POST | `/api/children` | Crea perfil con `name`, `age`, `grade` y `guardianConsent` |
| POST | `/api/children/{id}/update` | Actualiza nombre, edad y curso de un perfil propio |
| POST | `/api/children/{id}/delete` | Elimina un perfil propio y su historial asociado |
| POST | `/api/children/select` | Selecciona perfil para consultar seguimiento |
| POST | `/api/children/clear` | Quita la selección actual |
| GET | `/api/dashboard` | Estadísticas, habilidades, recomendación e historial |
| GET | `/api/reports/pdf` | Descarga reporte PDF |
| DELETE | `/api/account` | Elimina cuenta y datos asociados |

## Solo estudiante (`role=student`)

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/student/dashboard` | Consulta el resumen propio |
| POST | `/api/activities/{skillId}/start` | Inicia actividad con `level`: `basic`, `intermediate` o `advanced` |
| POST | `/api/activity-sessions/{id}/hint` | Registra solicitud y devuelve pista |
| POST | `/api/activity-sessions/{id}/answer` | Registra intento y devuelve retroalimentación |
| POST | `/api/activity-sessions/{id}/finish` | Finaliza sesión y calcula resultados |

## Reglas de acceso

- Una sesión infantil no puede consultar `/api/children`, `/api/dashboard` ni `/api/reports/pdf`.
- Una sesión de padre/tutor no puede iniciar ni responder actividades.
- El servidor comprueba que el perfil infantil pertenece a la cuenta responsable asociada.
- Las respuestas correctas no se envían al navegador al iniciar una actividad.
- El acceso por nombre es una simplificación para el MVP local, no autenticación suficiente para publicación abierta.


## Validación de nombres únicos

Al crear un perfil (`POST /api/children`), el servidor comprueba que el nombre normalizado no exista ya en ningún perfil de la instalación. Si está repetido:

```json
{
  "error": {
    "code": "duplicate_student_name",
    "message": "Ese nombre ya está registrado. Añade un apellido o un apodo diferente para identificar al estudiante."
  }
}
```

La validación es del lado del servidor y se serializa durante la comprobación/creación para evitar dos altas simultáneas en este MVP local.


## Gestión de perfiles (solo padre/tutor)

### Actualizar perfil

`POST /api/children/{id}/update`

```json
{"name": "Sofi Pérez", "age": 9, "grade": "4to de primaria"}
```

El perfil debe pertenecer a la cuenta familiar autenticada. El nombre debe seguir siendo único. La edición conserva las sesiones y resultados ya registrados.

### Eliminar perfil

`POST /api/children/{id}/delete`

Body vacío:

```json
{}
```

La eliminación exige sesión familiar y propiedad del perfil. Borra el perfil, sus sesiones de actividad, respuestas e historial relacionado; también invalida las sesiones de estudiante que estuvieran asociadas. Si el adulto tenía ese perfil seleccionado, la selección se limpia automáticamente.


## Adventure World 4.0

`GET /api/activities` devuelve las siete habilidades, los tres niveles, ``questionsPerActivity: 5`` y los tipos de minijuego admitidos (`choice`, `order`, `text`, `match`).

### Desbloqueo progresivo

`POST /api/activities/{skillId}/start` mantiene los mismos parámetros. El nivel básico siempre está disponible. El intermedio requiere una sesión básica completada de la misma habilidad; el avanzado requiere una sesión intermedia completada de esa habilidad. Si falta el requisito, responde `403 level_locked`.

No se exige una calificación mínima para desbloquear el siguiente nivel. Las sesiones previas de niveles posteriores se respetan para no cerrar el acceso a quienes migran desde una versión anterior.

### Minijuego de parejas

Las preguntas de tipo `match` incluyen `pairs`, una lista de objetos con `left` y `right`. La API no envía el campo `answer`. El cliente envía la correspondencia completa en el endpoint de respuesta; el servidor valida la respuesta con la clave privada almacenada en `QUESTION_BANK`.

Ejemplo de pregunta pública:

```json
{
  "id": "le-b5",
  "type": "match",
  "emoji": "🔤",
  "prompt": "Une cada letra con una palabra que comienza con ella.",
  "pairs": [
    {"left": "M", "right": "MESA"},
    {"left": "S", "right": "SOL"},
    {"left": "P", "right": "PATO"}
  ]
}
```

### Progreso por nivel

Los objetos de habilidad devueltos por `/api/student/dashboard` y `/api/dashboard` incluyen `levelSessions`, con el número de sesiones completadas en `basic`, `intermediate` y `advanced`. El panel familiar sigue consultando las sesiones finalizadas para sus reportes.

## 4.1 Notificaciones (solo adulto autenticado)

- `GET /api/notifications`: bandeja, no leídos, preferencias y estado de configuración SMTP.
- `POST /api/notifications/preferences/{childId}`: guarda `inactive`, `days` (1/3/5/7), `achievements`, `reinforcement`, `weekly`, `email`. Todos excepto days son booleanos.
- `POST /api/notifications/{id}/read`: marca un aviso propio.
- `POST /api/notifications/read-all`: marca todos los avisos propios.

Las escrituras requieren CSRF. El servidor comprueba la propiedad de los perfiles y avisos.
