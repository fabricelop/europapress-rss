# TTActualidad V3 — observación deportiva por web

Tendencias tiene prioridad sobre noticias. Esta acción es opcional, solo después de guardar y verificar la explicación editorial. No retrases ni bloquees el trabajo principal. Reutiliza fuentes ya investigadas. No crees reservas ni consultas deportivas adicionales para esta acción.

Si has comprobado un partido exacto y el motivo de una tendencia del lote está vinculado a él, registra como máximo una observación por partido mediante `public.ttv3_sports_web_observation(owner_id,p_args)` (proyecto autorizado ya conocido). Si desconoces la identidad de un partido ya registrado, omite la llamada antes de duplicarlo. No publiques, no ocultes ni cambies disposiciones.

Contrato:
```json
{"fixture":{"fixture_id":"fecha-competicion-local-visitante","home":"...","away":"...","competition":"...","kickoff_at":"ISO con zona","observed_at":"ISO con zona","state":"UNKNOWN","minute":null,"extra":null,"home_score":null,"away_score":null,"home_penalties":null,"away_penalties":null,"source_url":"https://...","final_status":null,"final_evidence":[]},"trends":[{"trend_id":"...","identity":"...","revision":1,"entered_top30_at":"ISO exacto","motive":"MATCH","evidence_url":"https://..."}]}
```
- Identificador estable en ASCII minúsculas, fecha del partido en Madrid, competición y equipos normalizados. Si existe, conserva exactamente identidad y fecha de inicio. No inventes datos.
- Estados: PREMATCH, LIVE, BREAK, EXTRA_TIME, PENALTIES, FINAL, SUSPENDED, INTERRUPTED, POSTPONED, CANCELLED, ABANDONED, ADMIN_RESULT, UNKNOWN. Si las fuentes discrepan, UNKNOWN sin marcador ni minuto. No deduzcas un final a partir del minuto 90, horario o ausencia de cambios.
- Motivos: TEAM, MATCH, PROVISIONAL_SCORE, MATCH_PREVIEW, GENERAL_MATCH_REACTION, GOAL, RED_CARD, CONFIRMED_INJURY, RECORD, INDEPENDENT_NEWS. Enlaza únicamente tendencias con identidad exacta y relación editorial acreditada.
- FINAL requiere dos fuentes independientes y fiables abiertas, del mismo encuentro y fecha, con final explícito y marcador coincidente. Usa FT, AET o PEN en final_status. Cada elemento de final_evidence incluye url, explicit_status (FT/AET/PEN), match_date (YYYY-MM-DD Madrid), home_score, away_score, home_penalties, away_penalties y evidence (texto breve acreditado). Si PEN exige tanda completa y coincidente. Nunca inventes un marcador ni una prueba.
- Si no consta un dato, null. Si la fuente no se puede abrir, no la uses para confirmar FINAL. Si la RPC rechaza, no repitas ni cambies datos arbitrariamente. Retención automática aún desactivada.
