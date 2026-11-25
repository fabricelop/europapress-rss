# V2 nativa: fase de diseño, no activar escrituras

25/11/2026. D1 original ttactualidad-v2-marks accesible por panel y Wrangler desde Windows: SELECT 1 devuelve acceso_ok=1, EXIT_CODE=0, rows_read=0, rows_written=0. El acceso de la app no se ha acreditado. No es necesaria una migración por este diagnóstico.

En este cambio aislado: P-X manual, ficha permanente V1 validada por ID para texto y foto, BUS-X, y comprobación de que no cambió la revisión durante la preparación. No es aún paridad de formato ni de permisos. V1 y otras secciones conservan sus URLs originales.

**NO instalar esta revisión como sustituto pleno de V2.** P-IA y visualización de la app antigua aún no acreditan el estado vigente de supresión/RE ni el hash completo. No afirmar que la URL de archivo o image_available autorizan su uso. No ampliar ni habilitar nuevos controles dependientes de D1 hasta integrar una fuente autorizada. Mantener R local separado.

**Prioridad solicitada: R compartida.** El Worker usa red_marks y su caché red_marks_snapshot: la columna entered_top30_at de la marca guarda realmente la fecha de pulsación; una marca vale solo si esa fecha es >= a la entrada actual de la tendencia. R se invalida al salir/reentrar, PU registra publicación y R en un batch con vínculos de tema, RE puede limpiar R. No copiar marcas locales a D1 sin reconciliación. El contador es exactamente el número sin R de un Top30 completo; si la fuente privada no está disponible es —/30. En esta fase se añade política Swift pura y tests de caducidad/estado desconocido/contador; no se conecta ni habilita una escritura R. La caducidad propuesta de snapshot móvil (120 s) es un límite conservador a validar con el proveedor autorizado, no un cambio de TTL del Worker. Se incorpora interfaz V2SharedMarksProvider, estado de UI R y contador, recepción explícita de cobertura completa y recibos con identidad de operación/estancia y lectura posterior. El proveedor de producción permanece nil; no hay red privada nueva ni cambios en D1. La bandera local se distingue en naranja. Próximo requisito: aprobación de seguridad para el canal de producción; si se autoriza el dominio original, reutilizar autenticación y lógica oficial, y si se propone un servicio diferente, pedir aprobación antes de desplegar. No usar otro dominio para sortear Cisco.

Arquitectura pendiente: integración oficial y autorizada, distinta del dominio bloqueado solo si está aprobada por el administrador de seguridad; nunca reenviar/proxy de la sesión del Worker, desactivar TLS/DNS, incorporar tokens administrativos en IPA, publicar estados privados en repositorios públicos, o usar SQL directo de escritura para imitar botones. Conservar una autoridad D1 y verificar identidad/revisión/episodio, idempotencia, recibos y cuota. Primera fase de D1: validar esquema y lecturas acotadas; siguiente: contrato de operaciones de alto nivel autenticadas y revisión de seguridad. Sin escrituras ni despliegues en producción; BOL separado en PR #586.

### Contrato de transporte R (borrador no desplegado)

Cliente Swift V2SharedMarksHTTPProvider con HTTPS, sesión efímera, sin cookies de administración ni redirecciones, Bearer de alcance exclusivo de la app inyectado por una futura autenticación autorizada. No hay origen ni token configurado; TTDashboard mantiene el proveedor nil. El contrato propuesto GET/POST /api/native/v1/marks usa TT_V2_NATIVE_MARKS_V1, cobertura completa, captured_at y marcas por ID; POST incluye UUID de operación, identidad exacta de estancia y estado deseado, exige recibo persistido y lectura posterior. La implementación de servidor NO existe aún: debe reutilizar reglas del Worker, un único D1, control de autorización y cuota, recibos reales y no confiar en campos enviados por el cliente. Solo una vez autorizado el origen/canal (SAP si dispositivo gestionado), implementar y probar servidor aislado. No publicar estados privados en GitHub ni usar token administrativo ni redirección al Worker bloqueado. Tres pruebas nuevas de transporte simulado, no contacto de red real. No distribuir nueva IPA hasta pruebas y decisión de canal.

### Build 110: candidato parcial, no paridad V2

Numeración interna 0.4.92/110 en app y extensión, comprobaciones de empaquetado principal y auxiliar alineadas; no cambia configuración de producción. R compartida no operativa: proveedor sin configurar, endpoint no desplegado, faltan autorización y pruebas reales. No recomendar instalar como sustitución completa de V2. P-IA de respaldo aún no acredita supresiones vigentes. Esperar CI completa; mantener app instalada hasta que el usuario decida explícitamente si desea una versión parcial y conozca sus limitaciones. No publicar ni modificar D1, V1, V2, PC o BOL.

### Build 111: rediseño de entrada V2

Pantalla principal nativa basada en estilos CSS originales V2, cabeceras Radar/BOL/PU, pestañas y contadores, Top30 compacto y acciones agrupadas. Aplicación anterior accesible por información de Radar. Noticias privadas, BOL, R y PU siguen sin conexión autorizada; no confundir maquetación con funcionamiento. No se ha verificado paridad visual en dispositivo. No ampliar permisos ni publicar.

### Build 112: correcciones tras revisión del usuario de build 111

La explicación visible y P-X/P-IA nativos usan el mismo formateador puro JS de V2 web-source/app.js en JavaScriptCore local, sin DOM, red ni ejecución de texto editorial como código. Dossier original conservado. BOL copia un prompt explícitamente de borrador, con selección de ID/revisión validada y Top30 completo reciente; no encola, no guarda, no publica, no permite afirmar persistencia sin recibo. Usuario deja aparcado VMware. R, PU y contador real, RE-X, REI-IA, Mostrar Imagen, Quitar IA, Noticias privadas y persistencia BOL siguen pendientes de canal autorizado; no presentar copia como sustituto total ni activar operaciones simuladas. CI y validación en dispositivo pendientes.

### Build 113: sesión original V2, no servidor nuevo

Acceso explícito en Radar mediante contraseña de V2, sesión firmada existente en memoria, TLS normal, sin redirecciones ni host alternativo. La clasificación oficial y el mapa completo de R se leen de las API originales; R se confirma mediante ACK y lectura posterior, sin reintentar automáticamente ni afirmar que existe recibo UUID de servidor. Contador PU de tendencias real de 24 h solo lectura. No guardar ranking privado ni cookie en caché. Fallback de GitHub separado, R desconocida si no hay sesión o clasificación válida. No habilitar PU de escritura, RE-X, REI-IA, visibilidad, Noticias privadas ni BOL operativo todavía. Conexión real depende de autorización y disponibilidad de red del dispositivo. No desplegar ni modificar Worker, D1 o automatizaciones.

### Siguiente incremento: Noticias y lectura original de imágenes

Consulta autenticada de lista maestra, paginación y búsqueda. Contadores separados de Noticias/Tendencias. Imágenes de tendencias desde endpoint privado existente con verificación del ETag SHA256; P-IA comparte manualmente. Sin cambios de D1/Worker/radar. Acciones de Noticias y visibilidad no habilitadas todavía. No distribuir antes de CI y prueba de conexión autorizada.

### Build 114

Corrección de expresión SwiftUI en lectura de imagen. Acciones PU, RE-X, REI-IA (solo incidencia admitida; recuperación de login no automatizada), Mostrar Imagen en V1/RSS, Quitar/Restaurar IA y R/PU/SUPRIMIR en Noticias mediante endpoints originales, con confirmación explícita e identidad/ACK. PU impide otra solicitud de la misma revisión durante la sesión; no hay garantía persistente tras reiniciar. REI-T conserva copia de prompt y BOL solo borrador. Sin cambios de radar, Worker, D1 ni tareas. Validación CI y conexión real pendientes.

### Build 115

RE-X para incidencias usa /api/incident-rex, según el estado editorial exacto permitido por el servidor. P-IA de Noticias usa /api/news-master-image/<id> autenticada, valida identidad, tamaño y MIME, y verifica prefijo SHA de imágenes fijadas; no descarga directamente el enlace bruto. Compartir manual, sin PU automático. Pegar IA pendiente de integrar el ticket de un solo uso y comprobar la lectura de imágenes manuales. CI y prueba real pendientes. No se altera producción.

### Build 116 (experimental, pendiente de CI)

Pegar IA: portapapeles o archivo PNG/JPEG/WebP, vista previa y confirmación; exacta revisión, catálogo original validado, ticket de 5 minutos, desactivar visibilidad V1/RSS y comprobar estado privado, enviar bytes y ticket de un solo uso al mismo endpoint Site que usa la web (sin contraseña/cookie); verificar recibo, catálogo, MIME y SHA256 tras guardar. No reenviar automáticamente. Las imágenes manuales se asocian solo en sesión autenticada con flags válidos, comprobación privada antes y después de recuperar el raster. No cambiar radar, D1, Worker, Sites ni automatizaciones. No se ha probado una subida real; los límites y errores de servicio podrían impedirla. Sin persistencia BOL desde chat, sin deduplicación duradera de PU tras reiniciar.

### Build 117: diagnóstico del login real

El usuario instaló build 116 y obtuvo el mensaje genérico de fallo de login. No se conoce todavía la causa. Diferenciar TLS/DNS/red, HTTP 401/403/429 y otros, respuesta ajena/redirect, cookie y sesión /api/me. Añadir prueba de conectividad GET /api/me sin credenciales, esperando 401 JSON unauthorized. Sin cambios de confianza TLS, DNS, MDM, Worker, D1, radar ni tareas. No registrar contraseña, cookies ni cuerpos. Prueba real de Safari y de app en el mismo iPhone pendiente.
