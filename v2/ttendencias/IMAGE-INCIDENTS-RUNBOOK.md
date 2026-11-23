# Incidencias de imagen en la ficha V2

El botón I aparece exclusivamente si existe un fallo registrado para la revisión
editorial visible. Abrirlo solicita el detalle por una ruta privada y no genera
ni reintenta imágenes. Se conserva el texto listo aunque falle su imagen.

Tendencias guarda `image_incident` en su ledger con ID, revisión, hash del texto,
comando, fecha y causa de una lista cerrada. Las excepciones desconocidas tienen
un mensaje genérico; no se publican errores crudos, URLs de chat o credenciales.
Se verifica CAS/readback y se respeta una imagen guardada o intento más nuevo.
El Top30 proyecta solo la disponibilidad del botón, sin detalles privados.

La web necesita desplegar estos cambios y el PC necesita la versión actualizada
del trabajador. `Update-V2-ImageIncidents.ps1` cambia solo image_worker_v2.py y
web_top30_v2.py, con copia, hash y sintaxis verificados; rechaza reemplazar una
versión local desconocida o un trabajador de imagen que siga en curso. No para
Chrome, tareas, daemon ni trabajos activos. Afecta a los siguientes procesos
individuales de imagen; no importa los fallos históricos de diarios locales.

Noticias ofrece el mismo detalle sobre un job de imagen tipado, por ID/revisión
y hash del registro READY. Una noticia sin imagen o sin job no es un fallo.
Su consumidor de imágenes todavía debe construirse; no se simulan incidencias.

El detalle se vuelve a validar en el servidor al pulsar I: si cambió revisión,
se guardó la imagen o hay un reintento vigente, no se muestra el error anterior.

## Rechazo de similitud con contenido de terceros (23/11/2026)

Cuando el propio chat de imagen, después del comando exacto, muestra la negativa
explícita de ImageGen por similitud con terceros, el capturador termina de
inmediato con `V2_IMAGE_THIRD_PARTY_SIMILARITY_REFUSAL`. No consume los 480 s
de espera de raster. El primer rechazo registra una incidencia
`retry_mode=original_metaphor_once` y permite un único segundo envío
**distinto**, con una metáfora cotidiana y personajes inventados; nunca copia
el diseño que originó el rechazo. Se usa otro chat, comando y journal
tras el cooldown establecido, sin bloquear otros candidatos. Si también
fracasa ese nuevo concepto, el journal queda `policy_blocked`,
el resumen `blocked` y la incidencia `retry_mode=none`, sin tercer envío.
El texto editorial y su hash no cambian; una revisión nueva sigue siendo
una identidad diferente. Las incidencias históricas terminales del primer
rechazo admiten exactamente una alternativa cuando queda presupuesto de envíos.

El prompt inicial prohíbe reproducir literalmente personajes/franquicias y pide
arquetipos originales y metáforas visuales, preservando el contexto editorial.
La detección examina solo mensajes del asistente posteriores al encargo verificado,
no un texto antiguo o una cita en el prompt del usuario. Otras esperas de ImageGen
y errores técnicos conservan sus plazos y reintentos existentes.

## Relevancia editorial obligatoria (23/11/2026)

La variante `original_metaphor` no debe rellenar el hueco con metáforas
intercambiables. El prompt exige conservar el tipo de noticia y al menos dos
hechos concretos de la ficha editorial, sin inventar afirmaciones ni copiar
personajes de terceros. Si no existe una escena original con vínculo visual
reconocible, instruye a NO generar imagen y responder solamente
`TT_V2_IMAGE_SKIP_NO_RELEVANT_GAG`. El lector detecta esa respuesta solo
cuando proviene del asistente posterior al comando propio; registra el error
`V2_IMAGE_NO_RELEVANT_GAG`, incidente con `retry_mode=none` y journal
`policy_blocked`, continúa con otras tendencias y conserva la explicación.
No hay una verificación semántica automática de los píxeles: la revisión
editorial humana sigue siendo necesaria para descartar imágenes incongruentes
que el generador llegue a producir. La ausencia de imagen es preferible a
ilustrar una tendencia con un gag que no significa nada sobre su noticia.
