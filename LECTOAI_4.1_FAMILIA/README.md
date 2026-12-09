# LECTOAI 4.1 — Adventure World y Familia

LECTOAI es un MVP web de apoyo educativo complementario para practicar habilidades de lectoescritura. Tiene dos espacios separados: **LECTOAI KIDS** para estudiantes y **LECTOAI FAMILIA** para padres o tutores.

> **Alcance académico:** LECTOAI no diagnostica ni trata la dislexia y no sustituye la evaluación ni el acompañamiento de profesionales especializados. Las recomendaciones son orientaciones de práctica basadas en resultados registrados dentro de la plataforma.

> **Privacidad:** este paquete está pensado para una demostración local. No publiques el sistema en Internet ni introduzcas datos personales reales de menores sin implementar y revisar consentimiento, privacidad, seguridad, HTTPS, copias de seguridad y los requisitos legales aplicables.

## 1. Requisitos

- Python 3.10 o superior.
- Chrome, Edge, Firefox o Safari actualizado.
- No requiere paquetes externos: usa Python estándar y SQLite.

## 2. Ejecutar en Windows

1. Descomprime `LECTOAI_4.1_FAMILIA.zip`.
2. Abre la carpeta `LECTOAI_4.1_FAMILIA`.
3. Si no tienes Python, instálalo desde https://www.python.org/downloads/ y marca **Add Python to PATH**.
4. Haz doble clic en `iniciar_windows.bat`.
5. Espera el mensaje `LECTOAI 4.1 está disponible en la dirección que se abre automáticamente`.
6. El navegador se abre automáticamente. Si el puerto 8000 está ocupado, esta versión usa el siguiente puerto libre (por ejemplo, 8001).

No abras `index.html` directamente: el servidor Python es necesario para iniciar sesión y guardar resultados.

## 3. Ejecutar en macOS o Linux

Desde una terminal dentro de la carpeta:

```bash
chmod +x iniciar.sh
./iniciar.sh
```

O ejecuta `python3 server.py`. El navegador se abrirá automáticamente en el puerto que haya quedado disponible.

## 4. Primer uso

### Crear el acceso familiar

1. En la portada elige **LECTOAI FAMILIA**.
2. Crea una cuenta con nombre, correo y contraseña.
3. Inicia sesión en el panel familiar.

### Registrar al estudiante

1. Abre **Estudiantes**.
2. Registra nombre, edad y curso.
3. Marca la confirmación de adulto responsable.
4. Guarda el perfil.

**Ya no se genera PIN ni código para el estudiante.** El niño entra escribiendo el nombre que registró el adulto. Cada nombre debe ser único en LECTOAI. Si el nombre ya está registrado en otro perfil, agrega apellido o un apodo distinto para diferenciarlo.

### Entrar a LECTOAI KIDS

1. Cierra la sesión familiar.
2. En la portada elige **LECTOAI KIDS**.
3. El estudiante escribe su nombre y entra a su espacio.
4. Toca una de las siete paradas del mapa para iniciar una actividad.

## 5. Qué incluye

### LECTOAI KIDS

- Mapa visual de siete áreas de práctica.
- Reconocimiento de letras.
- Letras y sonidos.
- Conciencia fonológica.
- Reconocimiento de sílabas.
- Decodificación de palabras.
- Práctica de lectura.
- Escritura y ortografía.
- Tres niveles de práctica: básico, intermedio y avanzado.
- Ejercicios de selección, escritura directa y ordenamiento.
- Pistas, lectura de instrucciones en voz alta, puntos, estrellas y logros.
- Preferencias de lectura: tamaño de letra, separación, resaltado de sílabas y reducción de animaciones.

### LECTOAI FAMILIA

- Registro de estudiantes.
- Seguimiento de actividades.
- Resultados por habilidad.
- Recomendaciones de refuerzo.
- Historial y descarga de reporte PDF.
- Acceso privado con cuenta de adulto.

## 6. Acceso infantil por nombre: límite del MVP

El acceso por nombre se ha elegido para que el niño no tenga que recordar un código o PIN. El servidor compara el nombre sin distinguir mayúsculas, tildes ni espacios repetidos.

Esta forma de acceso **no es suficiente para una publicación abierta en Internet**, porque otra persona podría escribir el nombre de un estudiante. Para una versión real se recomienda mantener la entrada sencilla, pero añadir un contexto controlado por el adulto (por ejemplo, aula o grupo) y una selección segura del perfil. La seguridad debe reforzarse sin exigir al niño una contraseña difícil.

## 7. Datos y migración

La base de datos se crea en `data/lectoai.sqlite3`.

Si tienes datos de una versión anterior, detén su servidor y copia ese archivo a la carpeta `data` de esta versión antes de iniciarla. Las columnas antiguas de código/PIN se conservan únicamente para compatibilidad con bases de datos previas; ya no forman parte del acceso infantil de esta versión.

## 8. Pruebas

Ejecuta:

```bash
python -m unittest discover -s tests -v
```

Las pruebas cubren registro familiar, acceso infantil por nombre, perfiles con nombres ambiguos, separación de permisos, actividades, reportes PDF y migración de base de datos.


## 9. Mejoras 3.1.1: navegación y nombres únicos

- La pantalla de acceso infantil ahora muestra un botón visible **Volver al inicio**.
- El formulario de registro de estudiantes incluye **Volver al panel familiar**.
- No se permite registrar nombres repetidos en la instalación, aunque cambien mayúsculas, tildes o espacios.
- Si el nombre ya existe, se solicita agregar apellido o apodo.
- La validación se ejecuta en el servidor para que no pueda saltarse desde el navegador.

La unicidad global es una decisión del MVP porque el estudiante entra solo con su nombre. Para una plataforma pública a mayor escala convendrá sustituir esta regla por un selector seguro de aula/familia, ya que muchas personas pueden compartir nombre.


## 10. LECTOAI 3.2 — Administración de perfiles familiares

Desde el panel de adulto ahora se puede:
- **Agregar** un estudiante con nombre único, edad y curso.
- **Editar** el nombre, edad y curso de un perfil propio. Los resultados y actividades existentes se conservan.
- **Eliminar** un perfil propio con confirmación. La eliminación borra también las actividades, respuestas e historial de reportes asociados y cierra las sesiones infantiles de ese perfil.
- **Ver seguimiento** sin perder el acceso a reportes y resultados.

La pantalla de administración y el formulario incluyen botones visibles para volver al panel familiar. La pantalla de acceso infantil incluye un botón visible para volver al inicio.

La API valida que el adulto solo pueda modificar perfiles de su propia cuenta. Los nombres continúan siendo únicos en toda la instalación, sin distinguir mayúsculas, tildes ni espacios repetidos, porque el acceso infantil se realiza solo por nombre.


## 11. LECTOAI 3.2.1 — Inicio seguro y verificación de versión

- Si el puerto 8000 está ocupado por una versión anterior, el servidor busca automáticamente el siguiente puerto libre hasta 8020.
- Al iniciar, abre automáticamente el navegador en la dirección correcta.
- La pantalla familiar muestra la etiqueta **VERSIÓN 4.1**.
- La página principal envía encabezados para evitar que el navegador reutilice una versión HTML antigua.
- Si una base de datos migrada contiene nombres duplicados, el panel muestra una advertencia y permite diferenciarlos editando el perfil. No fusiona ni elimina perfiles automáticamente para proteger el historial.


## 12. LECTOAI 4.0 — Adventure World

La experiencia infantil se organiza ahora como un mapa de siete mundos:

1. **Bosque de las Letras:** reconocer y comparar letras.
2. **Valle de los Sonidos:** relacionar sonidos iniciales y finales.
3. **Cueva de los Ecos:** conciencia fonológica, rimas y sílabas orales.
4. **Isla de las Sílabas:** separar y construir palabras.
5. **Montaña de las Palabras:** vocabulario, significados y categorías.
6. **Puente de la Lectura:** lectura y comprensión de textos breves.
7. **Ciudad de la Escritura:** completar y construir palabras.

### Niveles y desbloqueo

Cada mundo contiene tres niveles:
- **Primeros pasos (Básico):** siempre disponible.
- **Nuevos descubrimientos (Intermedio):** se abre al completar una aventura básica de ese mundo.
- **Gran aventura (Avanzado):** se abre al completar una aventura intermedia de ese mundo.

El sistema no exige una nota mínima para avanzar. El propósito es dar una ruta clara sin castigar errores. Los niveles ya practicados en versiones anteriores conservan su acceso.

### Minijuegos

Cada nivel tiene cinco ejercicios e incluye cuatro mecánicas:
- **Encuentra:** seleccionar la respuesta.
- **Construye:** ordenar letras o sílabas tocando piezas.
- **Escribe:** completar palabras o respuestas cortas.
- **Une parejas:** relacionar palabras, sonidos, sílabas, pistas o significados tocando una tarjeta de cada columna.

Las respuestas correctas se validan en el servidor. El navegador no recibe las respuestas correctas de antemano.

### Progreso y recompensas

- El mapa muestra el avance de los tres niveles de cada mundo.
- El panel de logros añade medallas por explorar tres o siete mundos y por completar todos los niveles de un mundo.
- Al terminar una aventura, el estudiante puede repetir el nivel, volver al mundo o avanzar al siguiente si ya está disponible.
- Las estadísticas y los reportes familiares siguen usando las sesiones completadas guardadas en SQLite.

### Migrar datos de una versión anterior

Para conservar las cuentas y los avances locales, detén el servidor anterior y copia `data/lectoai.sqlite3` a la carpeta `data` de esta versión antes de ejecutarla. No sobrescribas una base de datos más nueva con una copia antigua. Haz una copia de respaldo antes de migrar.


### Navegación visual del mapa

Se conserva el mapa ilustrado con su camino y siete paradas originales. El estudiante toca directamente un punto del mapa para entrar a un mundo. Dentro de cada mundo, los tres niveles aparecen como paradas de una ruta de aprendizaje, no como un catálogo de tarjetas. En pantallas pequeñas, el recorrido se adapta a una ruta vertical para conservar la navegación por mapa.


### Edad y dificultad en la versión 4.0

La edad y el curso se guardan en el perfil del estudiante, pero actualmente no cambian automáticamente las preguntas ni su dificultad. Los retos dependen del mundo y del nivel elegido (básico, intermedio o avanzado). El desbloqueo se basa en completar una aventura del nivel anterior, no en la edad ni en una nota mínima.

Para una adaptación por edad, se recomienda definir primero franjas de edad/curso y variantes de contenido dentro de cada nivel, manteniendo el avance también condicionado por el desempeño observado. La edad por sí sola no debería determinar el nivel de lectura.

## 13. LECTOAI 4.1 — Notificaciones familiares

Consulta [NOTIFICACIONES.md](NOTIFICACIONES.md) para las reglas, configuración, privacidad y correo SMTP opcional. Conserva el mapa y los niveles de 4.0.
