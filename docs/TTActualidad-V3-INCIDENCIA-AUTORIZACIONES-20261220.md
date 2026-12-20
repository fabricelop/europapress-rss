# TTActualidad V3 — incidencia de autorizaciones intermitentes en Dot

**Fecha:** 20/12/2026 (hora peninsular española, CET).  
**Estado:** incidencia de plataforma abierta; mejoría observada, causa sin demostrar.  
**Alcance:** Tendencias, explicaciones e imágenes de TTActualidad V3. Este documento es un registro de diagnóstico, no una modificación operativa ni una instrucción para desactivar controles de seguridad.

## 1. Síntomas y configuración

Las tareas automáticas originadas por señales nativas de Supabase/MCP fueron admitidas por Dot, pero algunas quedaron esperando tarjetas de revisión de OpenAI antes de consultar Supabase o entregar un JPEG al conector TTActualidad V3. Al caducar la ejecución sin progreso ni acuse, se acumulaban errores en Actividad en directo.

Se comprobó que ambos complementos, Supabase y TTActualidad V3, tenían seleccionada la opción **Allow all actions**. El propietario también había guardado instrucciones permanentes explícitas para las consultas, explicaciones, generación, persistencia y entrega privada habituales, respetando las revisiones obligatorias de la plataforma. Los permisos de aplicación no garantizan la ausencia de revisión de una acción.

La señal llega de Supabase a través de MCP; Slack es el canal de notificación de algunas tarjetas, no la fuente del trabajo. El contexto `existing_chat` corresponde al chat de Dot. No se verificó una vía soportada en esta cuenta para abrir automáticamente desde Dot un chat normal independiente: dos conversaciones normales de TTActualidad consultadas no admitían ese envío.

## 2. Evidencia comparativa

| Caso real | Resultado observado |
| --- | --- |
| Claudio / Borja Jiménez | Entregas de imagen correctas sin tarjeta observada en ese tramo; Borja confirmó Telegram 9473, JPEG 388897 B. |
| Getafe–Levante | Dos autorizaciones obligatorias (preparación de envío y guardado). Entrega Telegram 9449 tras aprobación, reusando el original. |
| Riazor | Un trabajador nuevo con las instrucciones vigentes requirió una tarjeta para una consulta previa de lectura; explicación confirmada en Telegram 9457. |
| Camavinga y Mella | Mismo trabajador reutilizado; Camavinga exigió una tarjeta para consultar caché editorial y Mella no mostró otra tarjeta. Ambas explicaciones se entregaron (9475 y 9477). |
| GHVIPNoche5 | Dos tarjetas; JPEG confirmado en Telegram 9484. El mismo trabajador atendió después otros envíos. |
| Marcos Llorente | En el mismo trabajador, no se recibió otra tarjeta durante el intento siguiente, pero la subida devolvió HTTP 503; no fue un fallo de autorización. Se conservó el JPEG, se comprobó el recibo exacto y el intento incierto se rearmó canónicamente. |
| Castro / #LALIGAEASPORTS | Telegram 9485 / 9486, JPEG 391086 / 398902 B, fichas PHOTO; acuses en 10,45 / 15,55 s. |
| Bragarnik / Coudet | Reutilización byte a byte de originales ya generados, Telegram 9488 / 9489, JPEG 396430 / 387198 B; acuses 7,75 / 9,14 s. |

El propietario ejecutó desde **ChatGPT normal** una consulta SELECT de estado de la cola del mismo proyecto Supabase y obtuvo respuesta correcta (`[]`) sin tarjeta. Desde Dot hubo consultas de lectura equivalentes que sí solicitaron revisión. Un trabajador persistente puede reducir avisos en algunos tramos, pero no garantiza una concesión global ni evita controles obligatorios. La reutilización de trabajadores ya existía; no se ha demostrado que cambiar de conversación sea la causa del problema.

El propietario confirma posteriormente un intervalo sin tarjetas y la llegada de imágenes. Esta mejora se registra como observación, no como prueba de que el problema haya desaparecido ni como atribución a una modificación concreta.

**Referencia de escalado oficial:** `c709e799dc0249999fe9ffd3b4ef5b5f`. Informe enviado al equipo de Dots de OpenAI con consentimiento del propietario para compartir diagnóstico. No se conoce aún el criterio interno que activó las revisiones ni existe una configuración soportada verificada que permita eliminarlas. Deben respetarse.

Documentación pública consultada: [permisos de aplicaciones](https://help.openai.com/en/articles/20001495-managing-app-permissions-in-chatgpt), [controles de Dot](https://learn.chatgpt.com/docs/dots/controls), [FAQ de acceso y seguridad de Dots](https://help.openai.com/en/articles/20001529-dots-privacy-security-and-safety-faqs).

## 3. Simplificación editorial y transferencia

- Vía normal mínima de explicación: admisión nativa y guardado validado sin lote/take editorial adicional cuando el caso ordinario cumple el contrato. Persistencia RECEIVED libera la plaza; el acuse Telegram se comprueba por separado. Los caminos manuales, revisiones y deportivos conservan sus guardas.
- La operación específica `consultar_explicacion_v3` se registró en el complemento TTActualidad V3 para evaluar si una consulta acotada es más adecuada que SQL genérico. La prueba desde ChatGPT devolvió **«Consulta no disponible»**. Queda por resolver la conexión autenticada y probar una consulta real; su mero registro no demuestra mejora ni autorización distinta.
- El búfer de imagen se amplió de un único archivo registrado a dos archivos duraderos dentro del máximo operativo existente de dos trabajos de imagen; **una sola generación ImageGen**. Se reprodujo BUFFER_BUSY cuando una entrega esperaba tarjeta y la otra tenía su JPEG. La corrección se verificó en producción: Castro pudo registrar y entregar su JPEG mientras Marcos Llorente tenía un envío incierto. Se mantiene la capacidad 4 explicaciones + 1 ImageGen, JPEG, y publicaciones/PU manuales.
- La recuperación acotada de imágenes expiradas antes de transferencia se amplió de uno a dos rearmes, manteniendo controles de vigencia, ausencia de transferencia/acuse, PU y trabajo activo. Se alineó la restricción de la tabla tras detectar un error 23514 en la prueba real; la transacción fallida no modificó reservas. Bragarnik y Coudet pasaron a PENDING y posteriormente fueron entregadas sin regenerar.
- No se añaden sondeos, ni se cambian horarios, flujos RADAR/BOL o cadencia de captura.

## 4. Elche e Iván Romero: errores de Actividad

La revisión de las 22:30 CET confirmó Elche (TT15, rev. 3) e Iván Romero (TT13, rev. 1), vigentes. Los errores informados como imágenes eran en realidad trabajos `EXPLICAR` caducados **sin take**: avisos Telegram 9452/9453, ninguna ficha editorial ni reserva de imagen. Las anteriores solicitudes de aprobación habían caducado; el límite de dos rearmes bloqueaba las ofertas nuevas.

A las **22:45 CET** se desplegó la ampliación acotada a un tercer rearme exclusivamente para explicaciones no tomadas, con oferta vigente, sin recibo, sin lease activa ni lote abierto. La restricción de base de datos se cambió de forma atómica junto al mecanismo; 9 comprobaciones aisladas pasaron. Ambas ofertas quedaron PENDING con contador 3 y reintento elegible a las 22:46:24 CET. Iván Romero fue admitido de nuevo y guardado/entregado en Telegram 9453 a las 22:49:31 CET; Elche permanece pendiente de admisión y verificación al redactar este registro.

## 5. Recuperación global a cinco minutos: pendiente de integración completa

Requisito aprobado: un error terminal demostrado libera inmediatamente ficha y plaza; cinco minutos **sin progreso real**, no tiempo total de generación sana, permite recuperación canónica de la explicación o imagen todavía elegible. No confundir una tarjeta obligatoria pendiente con abandono, no reenviar una transferencia con ACK incierto sin comprobación, reutilizar la última imagen válida cuando sea viable, no repetir PU ni publicación en X.

Un intento anterior de reducir esperas de sincronización produjo BACKEND_ERROR porque un invocador del rol real del sincronizador no podía leer el esquema privado de coordinación. Se restauró la función anterior y se comprobaron sincronización y pendientes. El enfoque seguro es usar el predicado de lease activa con SECURITY DEFINER de alcance mínimo (ejecutable por service_role), no conceder acceso amplio al esquema. Se ha probado el helper bajo `SET LOCAL ROLE service_role` en transacción revertida: una lease vigente se protege y una caducada deja de proteger. **La prueba integral del plan con el rol real y la migración global al umbral de cinco minutos siguen pendientes**, incluyendo manual/automático, terminal confirmado, tarjetas pendientes y ACK incierto. La revisión de seguridad de OpenAI es independiente de esta mejora.

Mantener seguimiento con casos naturales, guardado y ACK reales. La incidencia de autorizaciones no debe cerrarse solo porque algunas ejecuciones hayan vuelto a funcionar.

---

Documento de diagnóstico; no incluye credenciales, tokens, enlaces de aprobación, identificadores privados de usuarios ni datos de los registros compartidos con soporte.
