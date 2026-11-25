# V2 nativa: fase de diseño, no activar escrituras

25/11/2026. D1 original ttactualidad-v2-marks accesible por panel y Wrangler desde Windows: SELECT 1 devuelve acceso_ok=1, EXIT_CODE=0, rows_read=0, rows_written=0. El acceso de la app no se ha acreditado. No es necesaria una migración por este diagnóstico.

En este cambio aislado: P-X manual, ficha permanente V1 validada por ID para texto y foto, BUS-X, y comprobación de que no cambió la revisión durante la preparación. No es aún paridad de formato ni de permisos. V1 y otras secciones conservan sus URLs originales.

**NO instalar esta revisión como sustituto pleno de V2.** P-IA y visualización de la app antigua aún no acreditan el estado vigente de supresión/RE ni el hash completo. No afirmar que la URL de archivo o image_available autorizan su uso. No ampliar ni habilitar nuevos controles dependientes de D1 hasta integrar una fuente autorizada. Mantener R local separado.

Arquitectura pendiente: integración oficial y autorizada, distinta del dominio bloqueado solo si está aprobada por el administrador de seguridad; nunca reenviar/proxy de la sesión del Worker, desactivar TLS/DNS, incorporar tokens administrativos en IPA, publicar estados privados en repositorios públicos, o usar SQL directo de escritura para imitar botones. Conservar una autoridad D1 y verificar identidad/revisión/episodio, idempotencia, recibos y cuota. Primera fase de D1: validar esquema y lecturas acotadas; siguiente: contrato de operaciones de alto nivel autenticadas y revisión de seguridad. Sin escrituras ni despliegues en producción; BOL separado en PR #586.
