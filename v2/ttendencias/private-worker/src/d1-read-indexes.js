// One-time, additive indexes for D1's repeated read paths. No row is deleted.
export const READ_BUDGET_INDEXES=[
 ["re_requests","idx_v2_re_active_recent","CREATE INDEX IF NOT EXISTS idx_v2_re_active_recent ON re_requests(requested_at DESC,trend_id,base_revision,status) WHERE status IN ('requested','applied')"],
 ["image_suppressions","idx_v2_suppressions_recent","CREATE INDEX IF NOT EXISTS idx_v2_suppressions_recent ON image_suppressions(suppressed_at DESC,trend_id,revision)"],
 ["public_image_prefs","idx_v2_image_prefs_recent","CREATE INDEX IF NOT EXISTS idx_v2_image_prefs_recent ON public_image_prefs(updated_at DESC,trend_id,revision,visible)"],
 ["incident_rex_requests","idx_v2_incident_rex_recent","CREATE INDEX IF NOT EXISTS idx_v2_incident_rex_recent ON incident_rex_requests(requested_at DESC,trend_id,base_revision)"],
 ["incident_retry_requests","idx_v2_incident_retry_recent","CREATE INDEX IF NOT EXISTS idx_v2_incident_retry_recent ON incident_retry_requests(requested_at DESC,trend_id,base_revision)"],
 ["trend_image_retry_requests","idx_v2_image_retry_recent","CREATE INDEX IF NOT EXISTS idx_v2_image_retry_recent ON trend_image_retry_requests(requested_at DESC,trend_id,revision)"],
 ["publication_clicks","idx_v2_pu_rolling","CREATE INDEX IF NOT EXISTS idx_v2_pu_rolling ON publication_clicks(pressed_at_ms,event_id)"],
 ["trend_topic_links","idx_v2_topic_active","CREATE INDEX IF NOT EXISTS idx_v2_topic_active ON trend_topic_links(trend_id,revision,origin_trend_id,origin_revision) WHERE invalidated_at_ms IS NULL"]
];
// Called only by the existing 15-minute cron. No DDL or historical scans
// on browser polling. If a table does not exist yet, revisit on next cron.
export async function ensureReadBudgetIndexes(db){
 if(!db)return [];
 const schema=await db.prepare("SELECT name FROM sqlite_master WHERE type IN ('table','index')").all();
 const present=new Set((schema.results||[]).map(row=>row.name));
 const missing=READ_BUDGET_INDEXES.filter(([table,index])=>present.has(table)&&!present.has(index));
 if(missing.length)await db.batch(missing.map(([, ,sql])=>db.prepare(sql)));
 return missing.map(([,index])=>index);
}

// D1's planner can prefer the status index and sort an intermediate result
// even when the covering partial index already exists. The live read audit
// (2026-11-28) measured 205 -> 100 and 405 -> 200 rows for these two queries.
// No DDL here: keep old behavior if cron has not created the index yet.
export async function readRecentReRequests(db,limit){
 if(limit!==100&&limit!==200)throw Error("INVALID_RE_REQUEST_READ_LIMIT");
 const sql=limit===100
  ?"SELECT trend_id, base_revision, status FROM re_requests WHERE status IN ('requested','applied') ORDER BY requested_at DESC LIMIT 100"
  :"SELECT trend_id,base_revision FROM re_requests WHERE status IN ('requested','applied') ORDER BY requested_at DESC LIMIT 200";
 const indexed=sql.replace("FROM re_requests WHERE","FROM re_requests INDEXED BY idx_v2_re_active_recent WHERE");
 try{return await db.prepare(indexed).all();}
 catch(error){
  if(!/no such index\s*:\s*idx_v2_re_active_recent\b|no query solution/i.test(String(error?.message||error)))throw error;
  return db.prepare(sql).all();
 }
}
