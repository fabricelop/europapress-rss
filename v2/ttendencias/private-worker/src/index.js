import {delayEnabled,trendDelayBlocks,trendDelayUser,trendDelayMachine,projectTrendDelays,reconcileTrendDelays} from "./trend-delay.js";
// TTActualidad V2, private single-password frontend.
// NO V1 changes. Signed sessions; V2 D1 stores red marks and 15-minute radar.
import {captureRadar,loadRadar,mergeEditorialRadar,radarAgeMinutes} from "./radar.js";
import {readNews,readNewsRecord} from "./news.js";
import {readNewsMaster,actOnMaster,newsMasterPublicationCount,readBolImage} from "./news-master.js";
import {newsControls,newsView,newsAction,newsPublicationCount,newsManualImage,newsImage,publicNews,publicNewsImageVisibility,publicNewsArchivedIndex,newsWorkerControls} from "./news-actions.js";
import {readImageIncident} from "./image-incidents.js";
import {publicTrendImageRetries,trendImageRetry} from "./trend-image-retry.js";
import {clearlySameTrendTopic} from "./trend-topic-links.js";
import {userBulletin,machineBulletin,ownerMachineAuthorized} from "./trend-manual-bulletin.js";
import {radarInvUser,radarInvMachine} from "./radar-inv.js";
import {currentRadarArticle,newsMasterTable} from "./news-master.js";
import {ensureReadBudgetIndexes,readRecentReRequests} from "./d1-read-indexes.js";
// Private application and API assets require a session; only fixed public branding files are exempt.
const COOKIE = "__Host-ttv2";
const SESSION_VERSION = "v1";
const HOUR = 3600000;
const MAX_SESSION_HOURS = 30 * 24;
const SOURCE = "https://raw.githubusercontent.com/fabricelop/europapress-rss/feature/ttactualidad-v2-clean/v2/ttendencias/state/";
const ALLOWED = new Set(["web-top30.json", "listas.json"]);
const PUBLIC_BRAND_ASSETS = new Map([
  ["/icon.svg", "image/svg+xml; charset=utf-8"],
  ["/favicon.ico", "image/x-icon"],
  ["/apple-touch-icon.png", "image/png"],
  ["/icon-192.png", "image/png"],
  ["/icon-512.png", "image/png"],
  ["/manifest.webmanifest", "application/manifest+json; charset=utf-8"]
]);
const encoder = new TextEncoder();

function headers(extra = {}) {
  return {
    "Cache-Control": "no-store, private, max-age=0",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Resource-Policy": "same-origin",
    ...extra
  };
}
function result(text, status=200, extra={}) {
  return new Response(text, { status, headers: headers(extra) });
}
function json(data, status=200, extra={}) {
  return result(JSON.stringify(data), status, {"Content-Type":"application/json; charset=utf-8", ...extra});
}
function parseCookies(request) {
  const raw = request.headers.get("cookie") || "";
  for (const entry of raw.split(";")) {
    const [name, ...value] = entry.trim().split("=");
    if (name === COOKIE) return value.join("=");
  }
  return "";
}
function safeEqual(a,b) {
  if (typeof a !== "string" || typeof b !== "string") return false;
  const aa = encoder.encode(a), bb = encoder.encode(b);
  let diff = aa.length ^ bb.length;
  for (let i = 0; i < Math.max(aa.length,bb.length); i++) diff |= (aa[i] || 0) ^ (bb[i] || 0);
  return diff === 0;
}
function b64(bytes) {
  return btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"");
}
async function sha256(value) {
  return b64(await crypto.subtle.digest("SHA-256", encoder.encode(value)));
}
async function signature(data,secret) {
  const key = await crypto.subtle.importKey("raw",encoder.encode(secret),{name:"HMAC",hash:"SHA-256"},false,["sign"]);
  return b64(await crypto.subtle.sign("HMAC",key,encoder.encode(data)));
}
function configured(env) {
  return typeof env.AUTH_PASSWORD === "string" && env.AUTH_PASSWORD.length >= 16
    && typeof env.SESSION_SECRET === "string" && env.SESSION_SECRET.length >= 32;
}
function duration(env) {
  const hours = Number(env.SESSION_HOURS);
  return (Number.isFinite(hours) && hours >= 1 && hours <= MAX_SESSION_HOURS ? hours : 12) * HOUR;
}
async function newSession(env) {
  const expires = Date.now() + duration(env);
  const nonce = b64(crypto.getRandomValues(new Uint8Array(16)));
  const data = [SESSION_VERSION,expires,nonce].join(".");
  return data + "." + await signature(data, env.SESSION_SECRET);
}
async function isAuthorized(request,env) {
  if (!configured(env)) return false;
  const parts = parseCookies(request).split(".");
  if (parts.length !== 4 || parts[0] !== SESSION_VERSION) return false;
  const expires = Number(parts[1]);
  if (!Number.isSafeInteger(expires) || expires <= Date.now()
      || expires > Date.now() + MAX_SESSION_HOURS * HOUR) return false;
  if (!/^[A-Za-z0-9_-]{16,64}$/.test(parts[2])) return false;
  const data = parts.slice(0,3).join(".");
  return safeEqual(await signature(data,env.SESSION_SECRET),parts[3]);
}
function sameOrigin(request) {
  const origin = request.headers.get("origin");
  return origin === new URL(request.url).origin
    && request.headers.get("x-ttv2-action") === "1";
}

const TREND_ID = /^trv2-[a-f0-9]{24}$/;
function entryStamp(item) {return typeof item?.entered_top30_at==="string" ? item.entered_top30_at : "";}
const RE_DISPLAYED = new Set(["captured_review","ready","published"]);
const RE_PROCESSING = new Set(["review_pending","in_progress","capture_recovery"]);
// La imagen original permanece en GitHub: su ocultación es reversible y
// compartida mediante un indicador mínimo consultable desde el site público.
async function imageSuppressionsTable(db) {
  await db.prepare("CREATE TABLE IF NOT EXISTS image_suppressions (trend_id TEXT NOT NULL, revision INTEGER NOT NULL, suppressed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), PRIMARY KEY(trend_id,revision))").run();
  await db.prepare("CREATE TABLE IF NOT EXISTS public_image_prefs (trend_id TEXT NOT NULL, revision INTEGER NOT NULL, visible INTEGER NOT NULL CHECK(visible IN (0,1)), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), PRIMARY KEY(trend_id,revision))").run();
}
// Una cautela inicial para temas de especial sensibilidad. No pretende
// sustituir la revisión editorial ni inspecciona el contenido visual.
function sensitiveEditorial(item) {
  const words=String((item?.name||"")+" "+(item?.explanation||""))
    .normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase();
  return /\b(?:asesinat\w*|fallec\w*|muert\w*|suicid\w*|violacion\w*|abuso\s+sexual|agresion\s+sexual|menores?\s+de\s+edad|ninos?\s+(?:herid\w*|fallecid\w*|victim\w*)|atentad\w*|bombarde\w*|secuestro\w*|tortur\w*|cadaver\w*|victimas?\s+mortal\w*|catastrofe\w*|tragedia\w*|naufragio\w*|sangre|herid\w*\s+grave\w*)\b/u.test(words);
}
async function reXTable(db) {
  await db.prepare("CREATE TABLE IF NOT EXISTS re_x_context (trend_id TEXT NOT NULL, base_revision INTEGER NOT NULL, hints TEXT NOT NULL, PRIMARY KEY(trend_id,base_revision))").run();
}
async function incidentReXTable(db) {
  await db.prepare("CREATE TABLE IF NOT EXISTS incident_rex_requests (trend_id TEXT NOT NULL, base_revision INTEGER NOT NULL, hints TEXT NOT NULL, requested_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), PRIMARY KEY(trend_id,base_revision))").run();
}
async function incidentRetryTable(db) {
  await db.prepare("CREATE TABLE IF NOT EXISTS incident_retry_requests (trend_id TEXT NOT NULL, base_revision INTEGER NOT NULL, instructions TEXT NOT NULL DEFAULT '', requested_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), PRIMARY KEY(trend_id,base_revision))").run();
}
async function manualImageTicketsTable(db) {
  await db.prepare("CREATE TABLE IF NOT EXISTS manual_image_tickets (token_hash TEXT PRIMARY KEY, trend_id TEXT NOT NULL, revision INTEGER NOT NULL, sha256 TEXT NOT NULL, mime TEXT NOT NULL, bytes INTEGER NOT NULL, expires_at_ms INTEGER NOT NULL, redeemed_at_ms INTEGER)").run();
}
// The Top 30 UI and the public V1 bridge poll these same historical controls
// every few seconds. Reusing the read-only snapshot briefly saves the D1 free
// tier without deleting history or slowing the Windows editorial queue.
const editorialOverridesCache=new WeakMap();
const EDITORIAL_CACHE_URL="https://ttactualidad-v2-private-test.fabricelop.workers.dev/__ttv2_internal/overrides-snapshot-v2";
function editorialSnapshotTtlMs(){
  // Permanent shared read budget. Every owner action invalidates the D1
  // snapshot; keep the existing edge/in-memory TTLs for cross-POP freshness.
  return 180000;
}
function editorialEdgeCache(){return globalThis.caches?.default||null;}
async function clearEditorialOverridesCache(db){
  editorialOverridesCache.delete(db);
  // The shared D1 snapshot serves all Worker instances and locations. This
  // changes only materialized cache metadata, never any historic control.
  try{await db.prepare("UPDATE editorial_overrides_snapshot SET cached_at_ms=0 WHERE id=1").run();}
  catch(error){console.warn("TT_V2_EDITORIAL_SNAPSHOT_EVICT_PENDING",String(error));}
  const cache=editorialEdgeCache();
  if(cache){
    try{await cache.delete(new Request(EDITORIAL_CACHE_URL));}
    catch(error){console.warn("TT_V2_EDITORIAL_CACHE_EVICT_UNAVAILABLE",String(error));}
  }
}
async function publicEditorialOverrides(env) {
  if (!env.MARKS_DB) throw Error("OVERRIDES_STORAGE_UNAVAILABLE");
  const cached=editorialOverridesCache.get(env.MARKS_DB);
  if(cached&&cached.expires>Date.now())return cached.value;
  const edge=editorialEdgeCache();
  if(edge){
    try{
      const response=await edge.match(new Request(EDITORIAL_CACHE_URL));
      if(response?.ok){
        const snapshot=await response.json();
        if(Array.isArray(snapshot.re)&&Array.isArray(snapshot.visibility)){
          editorialOverridesCache.set(env.MARKS_DB,{expires:Date.now()+15000,value:Promise.resolve(snapshot)});
          return snapshot;
        }
      }
    }catch(error){console.warn("TT_V2_EDITORIAL_CACHE_READ_UNAVAILABLE",String(error));}
  }
  // A single indexed D1 row replaces six historical scans per polling client.
  // Unlike the edge cache, this works on workers.dev and across all POPs.
  let snapshotTableReady=false;
  try{
    await env.MARKS_DB.prepare("CREATE TABLE IF NOT EXISTS editorial_overrides_snapshot (id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT NOT NULL,cached_at_ms INTEGER NOT NULL)").run();
    snapshotTableReady=true;
    const row=await env.MARKS_DB.prepare("SELECT payload,cached_at_ms FROM editorial_overrides_snapshot WHERE id=1").first();
    if(row&&Number.isSafeInteger(row.cached_at_ms)&&Date.now()-row.cached_at_ms>=0&&Date.now()-row.cached_at_ms<editorialSnapshotTtlMs()){
      const snapshot=JSON.parse(row.payload);
      if(Array.isArray(snapshot.re)&&Array.isArray(snapshot.visibility)){
        editorialOverridesCache.set(env.MARKS_DB,{expires:Date.now()+15000,value:Promise.resolve(snapshot)});
        return snapshot;
      }
    }
  }catch(error){console.warn("TT_V2_EDITORIAL_SNAPSHOT_READ_FALLBACK",String(error));}
  const pending=(async()=>{
  await imageSuppressionsTable(env.MARKS_DB);
  await reXTable(env.MARKS_DB);
  await incidentReXTable(env.MARKS_DB);
  await incidentRetryTable(env.MARKS_DB);
  const [pending,images,preferences,contexts,incidents,retries]=await Promise.all([
    readRecentReRequests(env.MARKS_DB,200),
    env.MARKS_DB.prepare("SELECT trend_id,revision FROM image_suppressions ORDER BY suppressed_at DESC LIMIT 200").all(),
    env.MARKS_DB.prepare("SELECT trend_id,revision,visible FROM public_image_prefs ORDER BY updated_at DESC LIMIT 200").all(),
    env.MARKS_DB.prepare("SELECT trend_id,base_revision,hints FROM re_x_context LIMIT 200").all(),
    env.MARKS_DB.prepare("SELECT trend_id,base_revision,hints FROM incident_rex_requests ORDER BY requested_at DESC LIMIT 200").all(),
    env.MARKS_DB.prepare("SELECT trend_id,base_revision,instructions FROM incident_retry_requests ORDER BY requested_at DESC LIMIT 200").all()
  ]);
  const notes=new Map((contexts.results||[]).filter(x=>TREND_ID.test(x.trend_id)&&Number.isSafeInteger(x.base_revision)&&typeof x.hints==="string"&&x.hints.length<=1200).map(x=>[x.trend_id+":"+x.base_revision,x.hints]));
  const re=(pending.results||[]).filter(x=>TREND_ID.test(x.trend_id)&&Number.isSafeInteger(x.base_revision)&&x.base_revision>0).map(x=>{
    const hints=notes.get(x.trend_id+":"+x.base_revision);
    return hints?{...x,mode:"x",hints}:{...x,mode:"standard"};
  });
  const suppressed=(images.results||[]).filter(x=>TREND_ID.test(x.trend_id)&&Number.isSafeInteger(x.revision)&&x.revision>0);
  const visibility=(preferences.results||[]).filter(x=>TREND_ID.test(x.trend_id)&&Number.isSafeInteger(x.revision)&&x.revision>0&&(x.visible===0||x.visible===1));
  const incident_rex=(incidents.results||[]).filter(x=>TREND_ID.test(x.trend_id)&&Number.isSafeInteger(x.base_revision)&&x.base_revision>0&&typeof x.hints==="string"&&x.hints.trim().length>=10&&x.hints.length<=1200);
  const incident_retry=(retries.results||[]).filter(x=>TREND_ID.test(x.trend_id)&&Number.isSafeInteger(x.base_revision)&&x.base_revision>0&&typeof x.instructions==="string"&&x.instructions.length<=1200);
  return {re,incident_rex,incident_retry,suppressed,visibility};
  })();
  editorialOverridesCache.set(env.MARKS_DB,{expires:Date.now()+45000,value:pending});
  try{
    const snapshot=await pending;
    if(snapshotTableReady){
      try{await env.MARKS_DB.prepare("INSERT INTO editorial_overrides_snapshot(id,payload,cached_at_ms) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,cached_at_ms=excluded.cached_at_ms")
        .bind(JSON.stringify(snapshot),Date.now()).run();}
      catch(error){console.warn("TT_V2_EDITORIAL_SNAPSHOT_WRITE_FALLBACK",String(error));}
    }
    if(edge){
      try{await edge.put(new Request(EDITORIAL_CACHE_URL),new Response(JSON.stringify(snapshot),
        {headers:{"Content-Type":"application/json; charset=utf-8","Cache-Control":"public, max-age=45"}}));}
      catch(error){console.warn("TT_V2_EDITORIAL_CACHE_WRITE_UNAVAILABLE",String(error));}
    }
    return snapshot;
  }
  catch(error){if(editorialOverridesCache.get(env.MARKS_DB)?.value===pending)editorialOverridesCache.delete(env.MARKS_DB);throw error;}
}
// A Top 30 refresh may request 20-30 separate images. Never load six
// complete override tables for EACH raster: two indexed identity lookups
// preserve the same privacy/re-elaboration checks with constant D1 cost.
async function imageBlocked(db,trendId,revision) {
  await imageSuppressionsTable(db);
  const [suppressed,re]=await Promise.all([
    db.prepare("SELECT 1 AS blocked FROM image_suppressions WHERE trend_id=? AND revision=? LIMIT 1")
      .bind(trendId,revision).first(),
    db.prepare("SELECT 1 AS blocked FROM re_requests WHERE trend_id=? AND base_revision=? AND status IN ('requested','applied') LIMIT 1")
      .bind(trendId,revision).first()
  ]);
  return Boolean(suppressed||re);
}
async function imageVisibility(request,env) {
  if (!env.MARKS_DB)return json({error:"image_storage_not_configured"},503);
  if (request.method!=="POST"||!sameOrigin(request))return json({error:"method_not_allowed"},405);
  if(Number(request.headers.get("content-length")||0)>1024)return json({error:"invalid_payload"},413);
  let body;
  try{body=await request.json();}catch{return json({error:"invalid_payload"},400);}
  const {trend_id,revision,scope,hidden,visible}=body||{};
  if(!TREND_ID.test(trend_id)||!Number.isSafeInteger(revision)||revision<1||revision>100000||
     !((scope==="both"&&typeof hidden==="boolean")||(scope==="public"&&typeof visible==="boolean")))
    return json({error:"invalid_payload"},400);
  try{
    const ranking=await currentRanking(env);
    const current=ranking.find(x=>x.trend_id===trend_id);
    if(!current||current.revision!==revision||current.status!=="explicada"||current.re_in_progress===true)
      return json({error:"trend_not_current"},409);
    await imageSuppressionsTable(env.MARKS_DB);
    if(scope==="both"){
      if(hidden)
        await env.MARKS_DB.prepare("INSERT INTO image_suppressions(trend_id,revision) VALUES(?,?) ON CONFLICT(trend_id,revision) DO NOTHING").bind(trend_id,revision).run();
      else
        await env.MARKS_DB.prepare("DELETE FROM image_suppressions WHERE trend_id=? AND revision=?").bind(trend_id,revision).run();
    }else{
      await env.MARKS_DB.prepare("INSERT INTO public_image_prefs(trend_id,revision,visible) VALUES(?,?,?) ON CONFLICT(trend_id,revision) DO UPDATE SET visible=excluded.visible,updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')").bind(trend_id,revision,visible?1:0).run();
    }
    await clearEditorialOverridesCache(env.MARKS_DB);
    return json({ok:true,trend_id,revision,scope,hidden:scope==="both"?hidden:undefined,visible:scope==="public"?visible:undefined});
  }catch{return json({error:"image_visibility_unavailable"},503);}
}
async function currentRanking(env,{requireFresh=false}={}) {
  const upstream=await fetch(SOURCE+"web-top30.json",{headers:{"Accept":"application/json"},cf:{cacheTtl:15,cacheEverything:true}});
  if(!upstream.ok) throw Error("RANKING_UNAVAILABLE");
  const data=await upstream.json();
  if(data?.project!=="ttactualidad-v2" || !Array.isArray(data.items) || data.items.length!==data.count || data.items.length>40) throw Error("RANKING_INVALID");
  // The Cloudflare cron is the authoritative ranking for the private website.
  // Editorial explanations still come from the separate, read-only GitHub V2 ledger.
  let live=null;
  try{live=await loadRadar(env?.MARKS_DB);}catch(error){console.warn("TT_V2_RADAR_READ_FALLBACK",String(error));}
  const view=await mergeEditorialRadar(data,live);
  if(requireFresh){const captured=Date.parse(view.captured_at||view.observed_at||'');if(!Number.isFinite(captured)||Date.now()-captured>25*60000||captured>Date.now()+60000||view.items.length!==30)throw Error('RANKING_STALE');}
  return view.items;
}
// Marks are valid only for the current Top30 stay. The stored timestamp is
// the time of the owner's R/PU (legacy rows stored the entry timestamp).
// Cache the map; only confirmed complete ranking snapshots expire old marks.
async function cachedRedMarks(db){
  let available=false;
  try{
    await db.prepare("CREATE TABLE IF NOT EXISTS red_marks_snapshot (id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT NOT NULL,cached_at_ms INTEGER NOT NULL)").run();
    available=true;
    const row=await db.prepare("SELECT payload,cached_at_ms FROM red_marks_snapshot WHERE id=1").first();
    if(row&&Number.isSafeInteger(row.cached_at_ms)&&row.cached_at_ms>0&&Date.now()-row.cached_at_ms>=0&&Date.now()-row.cached_at_ms<600000){
      const parsed=JSON.parse(row.payload);
      if(Array.isArray(parsed))return parsed;
    }
  }catch(error){console.warn("TT_V2_MARKS_SNAPSHOT_READ_FALLBACK",String(error));}
  const rows=(await db.prepare("SELECT trend_id, entered_top30_at FROM red_marks").all()).results||[];
  if(available){
    try{await db.prepare("INSERT INTO red_marks_snapshot(id,payload,cached_at_ms) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,cached_at_ms=excluded.cached_at_ms")
      .bind(JSON.stringify(rows),Date.now()).run();}
    catch(error){console.warn("TT_V2_MARKS_SNAPSHOT_WRITE_FALLBACK",String(error));}
  }
  return rows;
}
async function invalidateMarksSnapshot(db){
  try{await db.prepare("UPDATE red_marks_snapshot SET cached_at_ms=0 WHERE id=1").run();}
  catch(error){console.warn("TT_V2_MARKS_SNAPSHOT_EVICT_PENDING",String(error));}
}
// Only use a complete, recent observed Top30. A stale/partial/failed capture
// must not clear marks; nor may an old capture erase a newer manual mark.
function validatedMarkCleanup(db,view){
  const captured=Date.parse(view?.captured_at||"");
  const items=view?.items;
  if(!db||!Number.isFinite(captured)||captured>Date.now()+60000||
     Date.now()-captured>45*60000||!Array.isArray(items)||items.length!==30)return null;
  const active=Object.create(null),ranks=new Set();
  for(const row of items){
    const entered=Date.parse(entryStamp(row));
    if(!TREND_ID.test(row.trend_id||"")||Object.hasOwn(active,row.trend_id)||
       !Number.isInteger(row.rank)||row.rank<1||row.rank>30||ranks.has(row.rank)||
       !Number.isFinite(entered)||entered>captured)return null;
    ranks.add(row.rank);active[row.trend_id]=new Date(entered).toISOString();
  }
  return {captured,stamp:new Date(captured).toISOString(),active:JSON.stringify(active)};
}
const MARK_CLEANUP_SQL="DELETE FROM red_marks WHERE julianday(entered_top30_at)<=julianday(?) AND NOT EXISTS (SELECT 1 FROM json_each(?) AS active WHERE active.key=red_marks.trend_id AND julianday(active.value)<=julianday(red_marks.entered_top30_at))";
export async function expireTrendMarks(db,view){
  const valid=validatedMarkCleanup(db,view);
  if(!valid)return false;
  const result=await db.prepare(MARK_CLEANUP_SQL).bind(valid.stamp,valid.active).run();
  if(result?.meta?.changes!==0)await invalidateMarksSnapshot(db);
  return true;
}
const lastMarkCleanup=new WeakMap();
const cleanupSchemaReady=new WeakMap();
const CLEANUP_STATE="SELECT captured_ms FROM red_marks_cleanup_v1 WHERE id=1";
const CLEANUP_GATE="NOT EXISTS (SELECT 1 FROM red_marks_cleanup_v1 WHERE id=1 AND captured_ms>=?)";
async function ensureCleanupSchema(db){
  let pending=cleanupSchemaReady.get(db);
  if(!pending){
    pending=db.batch([
      db.prepare("CREATE TABLE IF NOT EXISTS red_marks_cleanup_v1 (id INTEGER PRIMARY KEY CHECK(id=1),captured_ms INTEGER NOT NULL)"),
      db.prepare("CREATE TABLE IF NOT EXISTS red_marks_snapshot (id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT NOT NULL,cached_at_ms INTEGER NOT NULL)")
    ]);
    cleanupSchemaReady.set(db,pending);
    pending.catch(()=>{if(cleanupSchemaReady.get(db)===pending)cleanupSchemaReady.delete(db);});
  }
  await pending;
}
export async function expireTrendMarksOnce(db,view){
  const valid=validatedMarkCleanup(db,view);
  if(!valid)return false;
  const {captured,stamp,active}=valid;
  if(captured<=(lastMarkCleanup.get(db)||0))return false;
  let previous;
  try{previous=await db.prepare(CLEANUP_STATE).first();}
  catch(error){
    // No repeated DDL on ordinary polling; initialize only if the schema is absent.
    if(!/no such table[^\n]*red_marks_cleanup_v1/i.test(String(error)))throw error;
    await ensureCleanupSchema(db);
    previous=await db.prepare(CLEANUP_STATE).first();
  }
  if(Number.isSafeInteger(previous?.captured_ms)&&previous.captured_ms>=captured){
    lastMarkCleanup.set(db,previous.captured_ms);return false;
  }
  // D1 batch is atomic. Recheck the shared stamp in each statement so an older
  // or concurrent capture cannot clear newer R marks or redo the cleanup.
  // Refresh the marks snapshot only for a newly processed capture, in the same
  // transaction. No browser memory or cross-POP cache is authoritative here.
  const results=await db.batch([
    db.prepare(MARK_CLEANUP_SQL+" AND "+CLEANUP_GATE).bind(stamp,active,captured),
    db.prepare("UPDATE red_marks_snapshot SET cached_at_ms=0 WHERE id=1 AND cached_at_ms<>0 AND "+CLEANUP_GATE).bind(captured),
    db.prepare("INSERT INTO red_marks_cleanup_v1(id,captured_ms) VALUES(1,?) ON CONFLICT(id) DO UPDATE SET captured_ms=excluded.captured_ms WHERE excluded.captured_ms>red_marks_cleanup_v1.captured_ms").bind(captured)
  ]);
  if(results.some(x=>x?.success===false))throw Error("MARK_CLEANUP_UNCONFIRMED");
  lastMarkCleanup.set(db,captured);
  return true;
}
async function redMarks(request,env) {
  if(!env.MARKS_DB) return json({error:"marks_storage_not_configured"},503);
  if(request.method!=="GET" && (request.method!=="POST" || !sameOrigin(request))) return json({error:"method_not_allowed"},405);
  try {
    if(request.method==="GET"){
      // Keep polling cheap; the capture path expires departed marks, and
      // the UI also compares the mark timestamp to the current entry.
      const rows=await cachedRedMarks(env.MARKS_DB);
      const valid=new Map(rows.filter(row=>TREND_ID.test(row.trend_id)).map(row=>[row.trend_id,row.entered_top30_at]));
      return json({marks:Object.fromEntries(valid),captured_at:new Date().toISOString()});
    }
    if(Number(request.headers.get("content-length")||0)>1024) return json({error:"invalid_payload"},413);
    let body;
    try{body=await request.json();}catch{return json({error:"invalid_payload"},400);}
    if(!body || typeof body!=="object" || !TREND_ID.test(body.trend_id) || typeof body.entered_top30_at!=="string" || typeof body.marked!=="boolean") return json({error:"invalid_payload"},400);
    // Do not let an old open card mark a later visit or a departed trend.
    const timestamp=Date.parse(body.entered_top30_at);
    if(body.entered_top30_at.length>64 || !Number.isFinite(timestamp) || timestamp>Date.now()+3600000)
      return json({error:"invalid_entry_stamp"},400);
    let ranking;
    try{ranking=await currentRanking(env);}catch{return json({error:"ranking_unavailable"},503);}
    const current=ranking.find(row=>row.trend_id===body.trend_id);
    if(!current||Date.parse(entryStamp(current))!==timestamp)
      return json({error:"trend_entry_changed"},409);
    const stamp=new Date().toISOString();
    if(body.marked) await env.MARKS_DB.prepare("INSERT INTO red_marks (trend_id, entered_top30_at) VALUES (?,?) ON CONFLICT(trend_id) DO UPDATE SET entered_top30_at=excluded.entered_top30_at").bind(body.trend_id,stamp).run();
    else await env.MARKS_DB.prepare("DELETE FROM red_marks WHERE trend_id=?").bind(body.trend_id).run();
    await invalidateMarksSnapshot(env.MARKS_DB);
    return json({ok:true,trend_id:body.trend_id,marked:body.marked,marked_at:body.marked?stamp:null});
  }catch{return json({error:"marks_storage_unavailable"},503);}
}

async function reRequests(request,env) {
  if(!env.MARKS_DB)return json({error:"re_storage_not_configured"},503);
  if(request.method!=="GET" && (request.method!=="POST" || !sameOrigin(request)))
    return json({error:"method_not_allowed"},405);
  try {
    if(request.method==="GET") {
      const rows=(await readRecentReRequests(env.MARKS_DB,100)).results||[];
      return json({requests:rows});
    }
    if(Number(request.headers.get("content-length")||0)>4096)return json({error:"invalid_payload"},413);
    let body;
    try{body=await request.json();}catch{return json({error:"invalid_payload"},400);}
    const {trend_id,revision,entered_top30_at}=body||{};
    const mode=body?.mode===undefined?"standard":body.mode;
    const hints=mode==="x"&&typeof body?.hints==="string"?body.hints.trim():"";
    if((mode!=="standard"&&mode!=="x")||(mode==="x"&&(hints.length<10||hints.length>1200))||
       (mode==="standard"&&body?.hints!==undefined)||
       !TREND_ID.test(trend_id)||!Number.isSafeInteger(revision)||revision<1||revision>100000||
       typeof entered_top30_at!=="string"||entered_top30_at.length>64)
      return json({error:"invalid_payload"},400);
    let ranking;
    try{ranking=await currentRanking(env);}catch{return json({error:"ranking_unavailable"},503);}
    const current=ranking.find(x=>x.trend_id===trend_id);
    if(!current||current.revision!==revision||
        !["explicada","pendiente","en_elaboracion","incidencia"].includes(current.status))
      return json({error:"trend_not_current"},409);
    if(await trendDelayBlocks(env,trend_id,revision))return json({error:"trend_delayed"},409);
    if(mode==="x"&&current.re_in_progress===true)
      return json({error:"re_already_processing"},409);
    if(mode==="x"){
      await reXTable(env.MARKS_DB);
      await env.MARKS_DB.prepare("INSERT INTO re_x_context(trend_id,base_revision,hints) VALUES(?,?,?) ON CONFLICT(trend_id,base_revision) DO UPDATE SET hints=excluded.hints").bind(trend_id,revision,hints).run();
    }
    const enqueue=env.MARKS_DB.prepare(
      "INSERT INTO re_requests (trend_id, base_revision, entered_top30_at, status) VALUES (?,?,?,'requested') " +
      "ON CONFLICT(trend_id,base_revision) DO NOTHING"
    ).bind(trend_id,revision,entered_top30_at);
    if(mode==="standard"){
      // REI-T starts a new editorial episode: remove only this trend's R.
      // D1 commits the request and the removal together, or neither one.
      await env.MARKS_DB.batch([
        enqueue,
        env.MARKS_DB.prepare("DELETE FROM red_marks WHERE trend_id=?").bind(trend_id)
      ]);
      await invalidateMarksSnapshot(env.MARKS_DB);
    }else{
      // RE-X adds research hints; it must not alter the owner's R marks.
      await enqueue.run();
    }
    await clearEditorialOverridesCache(env.MARKS_DB);
    try{await invalidateTrendTopicLinks(env.MARKS_DB,trend_id);}catch(error){console.warn("TT_V2_TOPIC_LINK_INVALIDATION_PENDING",String(error));}
    return json({ok:true,queued:true,trend_id,base_revision:revision,mode,
      ...(mode==="standard"?{marked_red:false}:{})},202);
  }catch{return json({error:"re_storage_unavailable"},503);}
}

async function incidentReX(request,env) {
  if(!env.MARKS_DB)return json({error:"incident_storage_not_configured"},503);
  if(request.method!=="GET"&&(request.method!=="POST"||!sameOrigin(request)))
    return json({error:"method_not_allowed"},405);
  try {
    await incidentReXTable(env.MARKS_DB);
    if(request.method==="GET"){
      const data=await env.MARKS_DB.prepare("SELECT trend_id,base_revision FROM incident_rex_requests ORDER BY requested_at DESC LIMIT 200").all();
      return json({requests:data.results||[]});
    }
    if(Number(request.headers.get("content-length")||0)>4096)return json({error:"invalid_payload"},413);
    let body;
    try{body=await request.json();}catch{return json({error:"invalid_payload"},400);}
    const {trend_id,revision}=body||{};
    const hints=typeof body?.hints==="string"?body.hints.trim():"";
    if(!TREND_ID.test(trend_id)||!Number.isSafeInteger(revision)||revision<1||revision>100000||
       hints.length<10||hints.length>1200)return json({error:"invalid_payload"},400);
    let ranking;
    try{ranking=await currentRanking(env);}catch{return json({error:"ranking_unavailable"},503);}
    const current=ranking.find(x=>x.trend_id===trend_id);
    if(!current||current.revision!==revision||current.status!=="incidencia"||
       current.re_in_progress===true||!
       ["in_progress","capture_recovery","cancelled","captured_review","ready","published"].includes(current.editorial_status))
      return json({error:"incident_not_current"},409);
    // This is only a hint request. The poller must NEVER reset an in-flight
    // chat; it annotates the revision and the incident recovery worker decides.
    await env.MARKS_DB.prepare("INSERT INTO incident_rex_requests(trend_id,base_revision,hints) VALUES(?,?,?) ON CONFLICT(trend_id,base_revision) DO NOTHING").bind(trend_id,revision,hints).run();
    // RE-X on an incident also requests the guarded retry: the user should
    // not need to click a second button. The Windows incident worker remains
    // responsible for checking lease, journal and exact Chrome cleanup.
    await incidentRetryTable(env.MARKS_DB);
    await env.MARKS_DB.prepare("INSERT INTO incident_retry_requests(trend_id,base_revision,instructions) VALUES(?,?,?) ON CONFLICT(trend_id,base_revision) DO NOTHING").bind(trend_id,revision,"").run();
    await clearEditorialOverridesCache(env.MARKS_DB);
    try{await invalidateTrendTopicLinks(env.MARKS_DB,trend_id);}catch(error){console.warn("TT_V2_TOPIC_LINK_INVALIDATION_PENDING",String(error));}
    return json({ok:true,queued:true,trend_id,base_revision:revision},202);
  }catch{return json({error:"incident_rex_unavailable"},503);}
}

async function incidentRetry(request,env) {
  if(!env.MARKS_DB)return json({error:"incident_storage_not_configured"},503);
  if(request.method!=="GET"&&(request.method!=="POST"||!sameOrigin(request)))
    return json({error:"method_not_allowed"},405);
  try {
    await incidentRetryTable(env.MARKS_DB);
    if(request.method==="GET"){
      const rows=await env.MARKS_DB.prepare("SELECT trend_id,base_revision FROM incident_retry_requests ORDER BY requested_at DESC LIMIT 200").all();
      return json({requests:rows.results||[]});
    }
    if(Number(request.headers.get("content-length")||0)>4096)return json({error:"invalid_payload"},413);
    let body;
    try{body=await request.json();}catch{return json({error:"invalid_payload"},400);}
    const {trend_id,revision}=body||{};
    const instructions=typeof body?.instructions==="string"?body.instructions.trim():"";
    if(!TREND_ID.test(trend_id)||!Number.isSafeInteger(revision)||revision<1||revision>100000||
       (instructions.length>0&&instructions.length<10)||instructions.length>1200)
      return json({error:"invalid_payload"},400);
    let ranking;
    try{ranking=await currentRanking(env);}catch{return json({error:"ranking_unavailable"},503);}
    const current=ranking.find(x=>x.trend_id===trend_id);
    if(!current||current.revision!==revision||current.status!=="incidencia"||
       current.re_in_progress===true)return json({error:"incident_not_current"},409);
    // Only record explicit user intent. The local worker must verify the
    // previous lease, journal and exact Chrome shutdown before a new revision.
    await env.MARKS_DB.prepare("INSERT INTO incident_retry_requests(trend_id,base_revision,instructions) VALUES(?,?,?) ON CONFLICT(trend_id,base_revision) DO NOTHING").bind(trend_id,revision,instructions).run();
    await clearEditorialOverridesCache(env.MARKS_DB);
    try{await invalidateTrendTopicLinks(env.MARKS_DB,trend_id);}catch(error){console.warn("TT_V2_TOPIC_LINK_INVALIDATION_PENDING",String(error));}
    return json({ok:true,queued:true,trend_id,base_revision:revision},202);
  }catch{return json({error:"incident_retry_unavailable"},503);}
}

const UUID_V4=/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const MANUAL_MAX_BYTES=8*1024*1024;
async function manualImageTicket(request,env){
  if(!env.MARKS_DB)return json({error:"manual_image_storage_not_configured"},503);
  if(request.method!=="POST"||!sameOrigin(request))return json({error:"method_not_allowed"},405);
  if(Number(request.headers.get("content-length")||0)>1024)return json({error:"invalid_payload"},413);
  let body;
  try{body=await request.json();}catch{return json({error:"invalid_payload"},400);}
  const {trend_id,revision,sha256:contentHash,mime,bytes}=body||{};
  if(!TREND_ID.test(trend_id)||!Number.isSafeInteger(revision)||revision<1||revision>100000||
     !/^[a-f0-9]{64}$/.test(contentHash||"")||!Object.hasOwn(IMAGE_TYPES,mime)||
     !Number.isSafeInteger(bytes)||bytes<10000||bytes>MANUAL_MAX_BYTES)
    return json({error:"invalid_payload"},400);
  let ranking;
  try{ranking=await currentRanking(env);}catch{return json({error:"ranking_unavailable"},503);}
  const row=ranking.find(x=>x.trend_id===trend_id);
  if(!row||row.revision!==revision||row.status!=="explicada"||row.image_available===true||
     row.re_in_progress===true)return json({error:"manual_image_not_current"},409);
  try{
    await manualImageTicketsTable(env.MARKS_DB);
    const ticket=b64(crypto.getRandomValues(new Uint8Array(32)));
    const expires=Date.now()+5*60000;
    await env.MARKS_DB.prepare("INSERT INTO manual_image_tickets(token_hash,trend_id,revision,sha256,mime,bytes,expires_at_ms) VALUES(?,?,?,?,?,?,?)")
      .bind(await sha256(ticket),trend_id,revision,contentHash,mime,bytes,expires).run();
    return json({ok:true,ticket,expires_at_ms:expires,trend_id,revision});
  }catch(error){console.error('MANUAL_IMAGE_TICKET',String(error?.message||error).slice(0,160));return json({error:"manual_image_ticket_unavailable"},503);}
}
// The public Site redeems an unguessable 256-bit capability after verifying
// the actual raster and SHA. One redemption binds one exact revision only.
async function redeemManualImageTicket(request,env){
  if(!env.MARKS_DB)return json({error:"ticket_storage_unavailable"},503);
  if(request.method!=="POST")return json({error:"method_not_allowed"},405);
  if(Number(request.headers.get("content-length")||0)>1024)return json({error:"invalid_payload"},413);
  let body;
  try{body=await request.json();}catch{return json({error:"invalid_payload"},400);}
  if(typeof body?.ticket!=="string"||!/^[A-Za-z0-9_-]{43}$/.test(body.ticket))return json({error:"invalid_ticket"},400);
  try{
    await manualImageTicketsTable(env.MARKS_DB);
    const key=await sha256(body.ticket);
    const row=await env.MARKS_DB.prepare("UPDATE manual_image_tickets SET redeemed_at_ms=? WHERE token_hash=? AND redeemed_at_ms IS NULL AND expires_at_ms>? RETURNING trend_id,revision,sha256,mime,bytes")
      .bind(Date.now(),key,Date.now()).first();
    return row?json({...row,ok:true}):json({error:"ticket_expired_or_redeemed"},409);
  }catch{return json({error:"ticket_redemption_unavailable"},503);}
}
async function trendTopicLinksTable(db){
  await db.prepare("CREATE TABLE IF NOT EXISTS trend_topic_links (trend_id TEXT NOT NULL,revision INTEGER NOT NULL,origin_trend_id TEXT NOT NULL,origin_revision INTEGER NOT NULL,origin_name TEXT NOT NULL,created_at_ms INTEGER NOT NULL,invalidated_at_ms INTEGER,PRIMARY KEY(trend_id,revision,origin_trend_id,origin_revision))").run();
}
// Keep historic associations for audit, but never revive their icons after
// either end exits Top30, changes revision, or starts a new investigation.
async function invalidateTrendTopicLinks(db,trendId){
  await db.prepare("UPDATE trend_topic_links SET invalidated_at_ms=? WHERE invalidated_at_ms IS NULL AND (trend_id=? OR origin_trend_id=?)").bind(Date.now(),trendId,trendId).run();
}
// Publication history is immutable. Cache the exact 24-hour answer until the
// next event expires or ten minutes, whichever is sooner. PU evicts it.
async function cachedTrendPublications(db){
  let available=false;
  const now=Date.now();
  try{
    await db.prepare("CREATE TABLE IF NOT EXISTS trend_publication_snapshot (id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT NOT NULL,cached_at_ms INTEGER NOT NULL,expires_at_ms INTEGER NOT NULL)").run();
    available=true;
    const row=await db.prepare("SELECT payload,cached_at_ms,expires_at_ms FROM trend_publication_snapshot WHERE id=1").first();
    if(row&&Number.isSafeInteger(row.cached_at_ms)&&row.cached_at_ms>0&&now-row.cached_at_ms>=0&&now-row.cached_at_ms<600000&&Number.isSafeInteger(row.expires_at_ms)&&now<row.expires_at_ms){
      const parsed=JSON.parse(row.payload);
      if(Array.isArray(parsed))return parsed;
    }
  }catch(error){console.warn("TT_V2_PU_SNAPSHOT_READ_FALLBACK",String(error));}
  const data=await db.prepare("SELECT event_id,trend_id,revision,trend_name,pressed_at_ms FROM publication_clicks WHERE pressed_at_ms > ? AND pressed_at_ms <= ? ORDER BY pressed_at_ms ASC,event_id ASC LIMIT 500").bind(now-24*HOUR,now).all();
  const events=(data.results||[]).filter(x=>Number.isSafeInteger(x.pressed_at_ms));
  const expiry=Math.min(now+600000,...events.map(event=>event.pressed_at_ms+24*HOUR+1).filter(x=>x>now));
  if(available){
    try{await db.prepare("INSERT INTO trend_publication_snapshot(id,payload,cached_at_ms,expires_at_ms) VALUES(1,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,cached_at_ms=excluded.cached_at_ms,expires_at_ms=excluded.expires_at_ms")
      .bind(JSON.stringify(events),now,expiry).run();}
    catch(error){console.warn("TT_V2_PU_SNAPSHOT_WRITE_FALLBACK",String(error));}
  }
  return events;
}
async function invalidateTrendPublicationsSnapshot(db){
  try{await db.prepare("UPDATE trend_publication_snapshot SET cached_at_ms=0 WHERE id=1").run();}
  catch(error){console.warn("TT_V2_PU_SNAPSHOT_EVICT_PENDING",String(error));}
}
async function publicationCount(request,env) {
  if(!env.MARKS_DB)return json({error:"publication_storage_not_configured"},503);
  if(request.method!=="GET"&&(request.method!=="POST"||!sameOrigin(request)))
    return json({error:"method_not_allowed"},405);
  try {
    const db=env.MARKS_DB;
    await db.prepare("CREATE TABLE IF NOT EXISTS publication_clicks (event_id TEXT PRIMARY KEY, trend_id TEXT NOT NULL, revision INTEGER NOT NULL, trend_name TEXT NOT NULL, pressed_at_ms INTEGER NOT NULL)").run();
    await trendTopicLinksTable(db);
    let markedAt=null;
    if(request.method==="POST"){
      if(Number(request.headers.get("content-length")||0)>1024)return json({error:"invalid_payload"},413);
      let body;
      try{body=await request.json();}catch{return json({error:"invalid_payload"},400);}
      const {event_id,trend_id,revision}=body||{};
      if(typeof event_id!=="string"||!UUID_V4.test(event_id)||
         !TREND_ID.test(trend_id)||!Number.isSafeInteger(revision)||revision<1||revision>100000)
        return json({error:"invalid_payload"},400);
      let ranking;
      try{ranking=await currentRanking(env);}catch{return json({error:"ranking_unavailable"},503);}
      const item=ranking.find(x=>x.trend_id===trend_id&&x.revision===revision);
      if(!item||item.status!=="explicada"||item.re_in_progress===true)
        return json({error:"trend_not_current"},409);
      if(body.entered_top30_at!==undefined&&(!Number.isFinite(Date.parse(body.entered_top30_at))||Date.parse(body.entered_top30_at)!==Date.parse(entryStamp(item))))return json({error:"trend_entry_changed"},409);
      markedAt=new Date().toISOString();
      const related=ranking.filter(row=>clearlySameTrendTopic(item,row));
      // Registrar PU y R juntos; si falla una escritura, no registrar la otra.
      await db.batch([
        db.prepare("INSERT INTO publication_clicks(event_id,trend_id,revision,trend_name,pressed_at_ms) VALUES(?,?,?,?,?) ON CONFLICT(event_id) DO NOTHING")
          .bind(event_id,trend_id,revision,String(item.name).slice(0,150),Date.now()),
        db.prepare("INSERT INTO red_marks(trend_id,entered_top30_at) VALUES(?,?) ON CONFLICT(trend_id) DO UPDATE SET entered_top30_at=excluded.entered_top30_at")
          .bind(trend_id,markedAt),
        ...related.map(row=>db.prepare("INSERT INTO trend_topic_links(trend_id,revision,origin_trend_id,origin_revision,origin_name,created_at_ms) VALUES(?,?,?,?,?,?) ON CONFLICT(trend_id,revision,origin_trend_id,origin_revision) DO NOTHING")
          .bind(row.trend_id,row.revision,trend_id,revision,String(item.name).slice(0,150),Date.now()))
      ]);
      await Promise.all([invalidateMarksSnapshot(db),invalidateTrendPublicationsSnapshot(db)]);
    }
    const events=await cachedTrendPublications(db);
    const linked=await db.prepare("SELECT trend_id,revision,origin_trend_id,origin_revision,origin_name FROM trend_topic_links WHERE invalidated_at_ms IS NULL LIMIT 300").all();
    let links=(linked.results||[]).filter(row=>TREND_ID.test(row.trend_id)&&TREND_ID.test(row.origin_trend_id));
    if(links.length){
      try{
        const ranking=await currentRanking(env);
        const valid=new Map(ranking.filter(row=>row.re_in_progress!==true).map(row=>[row.trend_id,row.revision]));
        const expired=links.filter(row=>valid.get(row.trend_id)!==row.revision||valid.get(row.origin_trend_id)!==row.origin_revision);
        if(expired.length){
          await db.batch(expired.map(row=>db.prepare("UPDATE trend_topic_links SET invalidated_at_ms=? WHERE trend_id=? AND revision=? AND origin_trend_id=? AND origin_revision=? AND invalidated_at_ms IS NULL")
            .bind(Date.now(),row.trend_id,row.revision,row.origin_trend_id,row.origin_revision)));
          links=links.filter(row=>!expired.includes(row));
        }
      }catch(error){console.warn("TT_V2_TOPIC_LINK_RECONCILE_PENDING",String(error));}
    }
    return json({count:events.length,window_hours:24,events,links,marked_red:request.method==="POST",marked_at:markedAt});
  }catch{return json({error:"publication_counter_unavailable"},503);}
}


const HEX64=/^[a-f0-9]{64}$/;
const IMAGE_COMMAND=/^v2-img-trv2-[a-f0-9]{24}-r[1-9][0-9]*-a[1-9][0-9]*-[a-zA-Z0-9_-]{8,60}$/;
const IMAGE_TYPES={"image/png":"png","image/jpeg":"jpg","image/webp":"webp"};
async function imageRead(request,env,trendId) {
  // Same as V1: original raster lives on the isolated GitHub branch.
  // This endpoint requires the existing private site session.
  if(request.method!=="GET"||!TREND_ID.test(trendId))return json({error:"not_found"},404);
  const revision=Number(new URL(request.url).searchParams.get("revision"));
  if(!Number.isSafeInteger(revision)||revision<1||revision>100000)return json({error:"revision_invalid"},400);
  try {
    if(env.MARKS_DB){
      if(await imageBlocked(env.MARKS_DB,trendId,revision))
        return json({error:"image_hidden"},404);
    }
    const response=await fetch(SOURCE+"editorial-queue.json",{
      headers:{"Accept":"application/json"},cf:{cacheTtl:5,cacheEverything:true}});
    if(!response.ok)return json({error:"editorial_unavailable"},502);
    const queue=await response.json();
    if(queue?.step!=="04_editorial_queue"||queue.effects_enabled!==false)
      return json({error:"editorial_not_isolated"},503);
    const row=queue.items?.[trendId];
    const previous=(RE_PROCESSING.has(row?.status)||(row?.reason==="delay_refresh"&&row?.capture?.image?.status!=="saved"))&&row?.previous_revision===revision&&
      row?.revision===revision+1&&RE_DISPLAYED.has(row?.previous_status);
    const cap=previous?(row.previous_capture||{}):(row?.capture||{});
    const img=cap.image||{};
    if(row?.trend_id!==trendId||(!previous&&row?.revision!==revision)||
       !(previous||RE_DISPLAYED.has(row.status))||
       cap.revision!==revision||img.status!=="saved"||
       img.revision!==revision||img.backend!=="github_v1_style"||
       !HEX64.test(img.sha256||"")||!IMAGE_COMMAND.test(img.command_id||""))
       return json({error:"image_not_ready"},404);
    const ext=IMAGE_TYPES[img.mime];
    const legacyExpected="v2/ttendencias/generated-images/"+trendId+"-r"+revision+
                         "-"+img.sha256.slice(0,24)+"."+ext;
    const latestExpected="v2/ttendencias/generated-images/"+trendId+".image";
    if(!ext||![legacyExpected,latestExpected].includes(img.path))
      return json({error:"image_identity_invalid"},409);
    const raw="https://raw.githubusercontent.com/fabricelop/europapress-rss/"+
      "feature/ttactualidad-v2-clean/"+img.path;
    // Stable latest-image URLs must never serve a cached previous raster.
    const original=await fetch(raw,{headers:{"Accept":img.mime},cf:{cacheTtl:0,cacheEverything:false}});
    if(!original.ok)return json({error:"image_missing"},404);
    const buffer=await original.arrayBuffer();
    if(buffer.byteLength<100000||buffer.byteLength>8388608||
       await sha256Bytes(buffer)!==img.sha256)
      return json({error:"image_integrity_invalid"},502);
    const first=new Uint8Array(buffer.slice(0,16));
    const png=first.slice(0,8).every((v,i)=>v===[137,80,78,71,13,10,26,10][i]);
    const jpg=first[0]===255&&first[1]===216&&first[2]===255;
    const webp=String.fromCharCode(...first.slice(0,4))==="RIFF"&&
               String.fromCharCode(...first.slice(8,12))==="WEBP";
    if(!({"image/png":png,"image/jpeg":jpg,"image/webp":webp})[img.mime])
      return json({error:"image_format_invalid"},502);
    return new Response(buffer,{headers:headers({
      "Content-Type":img.mime,"ETag":'"'+img.sha256+'"',
      "Cache-Control":"no-store, max-age=0",
      "Content-Disposition":"inline"})});
  } catch {
    return json({error:"image_read_unavailable"},503);
  }
}
async function sha256Bytes(bytes){return [...new Uint8Array(await crypto.subtle.digest("SHA-256",bytes))].map(b=>b.toString(16).padStart(2,"0")).join("");}

const LOGIN = `<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex,nofollow"><meta name="color-scheme" content="dark"><title>TTActualidad V2 · Acceso privado</title><meta name="theme-color" content="#090b0f"><meta name="apple-mobile-web-app-capable" content="yes"><link rel="icon" href="/icon.svg" type="image/svg+xml"><link rel="icon" href="/favicon.ico" sizes="32x32" type="image/x-icon"><link rel="apple-touch-icon" href="/apple-touch-icon.png" sizes="180x180"><link rel="manifest" href="/manifest.webmanifest"><style>body{background:#090b0f;color:#f2f5fa;min-height:100vh;display:grid;place-items:center;font:16px system-ui;margin:0}main{padding:32px;width:min(380px,90vw);background:#171c26;border:1px solid #354052;border-radius:16px}h1{font-size:22px}input,button{font:inherit;padding:13px;border-radius:9px;width:100%;box-sizing:border-box;margin-top:10px}input{background:#0c111c;color:white;border:1px solid #667187}button{background:#e25d44;color:white;font-weight:700;border:0;cursor:pointer}p{color:#a6b4c7}#msg{color:#ffaaaa}</style></head><body><main><h1>TTActualidad V2</h1><p>Acceso privado</p><form id="f"><label for="p">Contraseña</label><input id="p" type="password" minlength="16" autocomplete="current-password" required autofocus><button type="submit">Entrar</button><p id="msg" role="status"></p></form></main><script>document.getElementById("f").addEventListener("submit",async e=>{e.preventDefault();const b=e.target.querySelector("button");b.disabled=true;try{const r=await fetch("/api/login",{method:"POST",headers:{"content-type":"application/json","x-ttv2-action":"1"},body:JSON.stringify({password:document.getElementById("p").value}),credentials:"same-origin"});document.getElementById("p").value="";if(!r.ok){document.getElementById("msg").textContent="Contraseña incorrecta o acceso no configurado.";return}location.replace("/")}catch{document.getElementById("msg").textContent="No se pudo iniciar sesión."}finally{b.disabled=false}})</script></body></html>`;
export default {
  async scheduled(controller,env,ctx) {
    // The local ImageGen worker saves images straight to the V2 GitHub queue.
    // V1 approval hooks never see that event. Reconcile the verified public
    // projection on the existing 15-minute cron, without GitHub API calls.
    if(ctx?.waitUntil)ctx.waitUntil((async()=>{
      try {
        const response=await fetch("https://ttactualidad.rainyraven22.chatgpt.site/api/automatic-trend-image-notifications",{
          method:"POST",headers:{"x-tt-v2-cron":"automatic-image-check"},
          signal:AbortSignal.timeout(25000)
        });
        if(!response.ok)console.warn("V2_IMAGE_NOTIFICATION_CHECK_HTTP",response.status);
      }catch(error){console.warn("V2_IMAGE_NOTIFICATION_CHECK_FAILED",String(error?.message||error).slice(0,80));}
    })());
    // A failed radar read must still fail visibly in Cron Events.
    const snapshot=await captureRadar(env.MARKS_DB);
    try{const indexes=await ensureReadBudgetIndexes(env.MARKS_DB);if(indexes.length)console.log("TT_V2_D1_READ_INDEXES_CREATED",indexes.join(","));}catch(error){console.warn("TT_V2_D1_READ_INDEXES_PENDING",String(error));}
    // The radar itself has stable IDs and entry dates; no extra source request.
    // Prefer a newer GitHub ranking if one is already available to the UI;
    // the state route also reconciles it, without scheduling new cron jobs.
    try{
      const view=await mergeEditorialRadar({items:[]},snapshot,Date.parse(snapshot.captured_at));
      await expireTrendMarksOnce(env.MARKS_DB,view);
    }catch(error){console.warn("TT_V2_R_MARK_EXPIRY_PENDING",String(error));}
  },
  async fetch(request,env,ctx) {
    const url = new URL(request.url);
    if (url.pathname === "/health") return json({ok:true,service:"ttactualidad-v2-private",configured:configured(env),image_storage:"github",image_flow:"same-chat",build:"v2-re-x-20261115",delay_inv_build:"20261203-1",trend_delay_enabled:delayEnabled(env),radar_inv_enabled:env.RADAR_INV_ENABLED==="YES",news_view:"v2-news-inbox-20261116",news_layout:"compact-ready-20261116",news_radar_interval_minutes:15,image_incidents:"v2-image-incidents-20261116",news_actions:"news-workflow-20261116"});
    // El sistema puede solicitar iconos sin cookie al crear el acceso directo en iOS.
    // Solo estos nombres fijos son públicos; nunca se sirven otros recursos sin sesión.
    if (PUBLIC_BRAND_ASSETS.has(url.pathname)) {
      if (request.method !== "GET" && request.method !== "HEAD") return json({error:"method_not_allowed"},405);
      const response = await env.ASSETS.fetch(request);
      const h = new Headers(response.headers);
      h.set("Content-Type", PUBLIC_BRAND_ASSETS.get(url.pathname));
      h.set("Cache-Control", "public, max-age=3600");
      h.set("X-Content-Type-Options", "nosniff");
      h.set("Cross-Origin-Resource-Policy", "same-origin");
      return new Response(response.body,{status:response.status,headers:h});
    }
    // Única ruta pública adicional: devuelve identificadores y revisiones,
    // nunca contraseñas, marcas privadas, explicaciones ni imágenes.
    if(url.pathname==="/api/news-worker-controls")return newsWorkerControls(request,env,{json});
    // The PC watches only for explicit BOL requests. No hourly editorial cron.
    if(url.pathname==="/api/trend-bulletin-machine")return machineBulletin(request,env,{json});
    if(url.pathname==="/api/trend-delay-machine")return trendDelayMachine(request,env,{json,authorized:ownerMachineAuthorized,ranking:()=>currentRanking(env,{requireFresh:true})});
    if(url.pathname==="/api/radar-inv-machine"){
      return radarInvMachine(request,env,{json,authorized:ownerMachineAuthorized,readRadar:async id=>{await newsMasterTable(env.MARKS_DB);return currentRadarArticle(id);}});
    }
    if(url.pathname==="/api/public-news-controls"){
      if(request.method!=="GET")return json({error:"method_not_allowed"},405);
      try{return json({schema_version:1,project:"ttittulares-v2",actions:[]});}catch{return json({error:"news_controls_unavailable"},503);}
    }
    if(url.pathname==="/api/public-news-image-visibility")
      return publicNewsImageVisibility(request,env,{json});
    if(url.pathname==="/api/public-news-archived-index")
      return publicNewsArchivedIndex(request,env,{json});
    if(url.pathname==="/api/public-news"){
      if(request.method!=="GET")return json({error:"method_not_allowed"},405);
      try{return json(await publicNews(env),200,{"Access-Control-Allow-Origin":"*"});}catch{return json({error:"news_unavailable"},503);}
    }
    if(url.pathname==="/api/public-news-master"){
      if(request.method!=="GET")return json({error:"method_not_allowed"},405);
      try{return json(await readNewsMaster(env,url.searchParams),200,{"Access-Control-Allow-Origin":"*","Cache-Control":"no-store"});}
      catch{return json({error:"news_master_unavailable"},503,{"Access-Control-Allow-Origin":"*"});}
    }
    if(url.pathname==="/api/public-news-image")return newsImage(request,env,{json,headers},true);
    if (url.pathname === "/api/public-editorial-overrides") {
      if(request.method!=="GET")return json({error:"method_not_allowed"},405);
      try{return json({schema_version:1,...await publicEditorialOverrides(env)});}
      catch{return json({error:"editorial_overrides_unavailable"},503);}
    }
    if(url.pathname==="/api/public-trend-image-retries")return publicTrendImageRetries(request,env,{json});
    if (!configured(env)) return result("Acceso privado no configurado",503);
    if (url.pathname === "/api/image-ingest-ready" || url.pathname === "/api/image-ingest") return json({error:"image_backend_migrated_to_github"},410);
    if (url.pathname === "/api/manual-image-ticket/redeem") return redeemManualImageTicket(request,env);
    if (url.pathname === "/api/login") {
      if (request.method !== "POST" || !sameOrigin(request)) return json({ok:false},403);
      // Five approximate login attempts per minute per network origin, no KV writes.
      // The counter is local to a Cloudflare location, not a global strict lock.
      if (env.LOGIN_LIMITER) {
        const ip=request.headers.get("cf-connecting-ip") || "missing-ip";
        const verdict=await env.LOGIN_LIMITER.limit({key:"ttv2-login:"+ip});
        if (!verdict.success) return json({ok:false,error:"too_many_attempts"},429,{"Retry-After":"60"});
      }
      if (Number(request.headers.get("content-length") || 0) > 2048) return json({ok:false},413);
      let password = "";
      try {const obj=await request.json();password=typeof obj.password==="string" ? obj.password : "";}catch{}
      if (password.length < 16 || password.length > 256
          || !safeEqual(await sha256(password),await sha256(env.AUTH_PASSWORD))) return json({ok:false},401);
      const token=await newSession(env);
      return json({ok:true},200,{"Set-Cookie":COOKIE+"="+token+"; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age="+Math.floor(duration(env)/1000)});
    }
    const authorized = await isAuthorized(request,env);
    if (url.pathname === "/api/logout") {
      if (!authorized || request.method !== "POST" || !sameOrigin(request)) return json({ok:false},403);
      return json({ok:true},200,{"Set-Cookie":COOKIE+"=; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=0"});
    }
    if (!authorized) {
      if (request.method === "GET" && (url.pathname === "/" || url.pathname === "/index.html"))
        return result(LOGIN,200,{"Content-Type":"text/html; charset=utf-8","Content-Security-Policy":"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self'; manifest-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"});
      return json({error:"unauthorized"},401);
    }
    if (url.pathname === "/api/me") return json({authenticated:true});
    if(url.pathname==="/api/trend-bulletin")return userBulletin(request,env,{json,sameOrigin});
    if (url.pathname === "/api/image-incidents") {
      if(request.method!=="GET")return json({error:"method_not_allowed"},405);
      try{return json(await readImageIncident({project:url.searchParams.get("project"),id:url.searchParams.get("id"),revision:Number(url.searchParams.get("revision"))}));}
      catch(error){const status=error.message==="IMAGE_INCIDENT_ID_INVALID"?400:error.message==="IMAGE_INCIDENT_REVISION_CHANGED"?409:503;return json({error:status===400?"invalid_image_identity":status===409?"image_revision_changed":"image_incident_unavailable"},status);}
    }
    if(url.pathname==="/api/trend-image-retry"){
      const response=await trendImageRetry(request,env,{json,sameOrigin,currentRanking});
      if(request.method==="POST"&&response.ok)await clearEditorialOverridesCache(env.MARKS_DB);
      return response;
    }
    if(url.pathname==="/api/trend-delay")return trendDelayUser(request,env,{json,sameOrigin,ranking:()=>currentRanking(env,{requireFresh:true})});
    if(url.pathname==="/api/radar-inv")return radarInvUser(request,env,{json,sameOrigin,readRadar:async id=>{await newsMasterTable(env.MARKS_DB);return currentRadarArticle(id);}});
    if(url.pathname==="/api/news-master-action")return actOnMaster(request,env,{json,sameOrigin});
    if(url.pathname==="/api/news-master-publications")return newsMasterPublicationCount(env,{json});
    if(url.pathname.startsWith("/api/news-master-image/"))return readBolImage(request);
    if(url.pathname==="/api/news-master"){
      if(request.method!=="GET")return json({error:"method_not_allowed"},405);
      try{return json(await readNewsMaster(env,url.searchParams,{privateView:true}));}
      catch{return json({error:"news_master_unavailable"},503);}
    }
    if(url.pathname==="/api/news-actions")return newsAction(request,env,{json,sameOrigin});
    if(url.pathname==="/api/news-publication-count")return newsMasterPublicationCount(env,{json});
    if(url.pathname==="/api/news-manual-image")return newsManualImage(request,env,{json,sameOrigin});
    if(url.pathname==="/api/news-image")return newsImage(request,env,{json,headers});
    if (url.pathname.startsWith("/api/news/")) {
      if(request.method!=="GET")return json({error:"method_not_allowed"},405);
      try{return json(await readNewsRecord(url.pathname.slice("/api/news/".length),Number(url.searchParams.get("revision"))));}
      catch(error){const status=error.message==="NEWS_RECORD_ID_INVALID"?400:error.message==="NEWS_RECORD_NOT_READY"?409:503;return json({error:status===409?"news_not_ready":status===400?"invalid_news_identity":"news_record_unavailable"},status);}
    }
    if (url.pathname === "/api/news") {
      if(request.method!=="GET")return json({error:"method_not_allowed"},405);
      try{return json(await newsView(env,url.searchParams));}
      catch(error){return json({error:error.message==="NEWS_FILTER_INVALID"?"invalid_news_filter":"news_unavailable"},error.message==="NEWS_FILTER_INVALID"?400:503);}
    }
    if (url.pathname.startsWith("/api/image/")) return imageRead(request,env,url.pathname.slice("/api/image/".length));
    if (url.pathname === "/api/image-visibility")return imageVisibility(request,env);
    if (url.pathname === "/api/marks") return redMarks(request,env);
    if (url.pathname === "/api/re-explain") return reRequests(request,env);
    if (url.pathname === "/api/incident-rex") return incidentReX(request,env);
    if (url.pathname === "/api/incident-retry") return incidentRetry(request,env);
    if (url.pathname === "/api/manual-image-ticket") return manualImageTicket(request,env);
    if (url.pathname === "/api/publication-count") return publicationCount(request,env);
    if (url.pathname.startsWith("/api/state/")) {
      if (request.method !== "GET") return json({error:"method_not_allowed"},405);
      const name = url.pathname.slice("/api/state/".length);
      if (!ALLOWED.has(name)) return json({error:"not_found"},404);
      const upstream=await fetch(SOURCE+name,{headers:{"Accept":"application/json"},cf:{cacheTtl:30,cacheEverything:true}});
      if (!upstream.ok) return json({error:"source_unavailable"},502);
      const body=await upstream.text();
      if (body.length>2000000) return json({error:"oversized_source"},502);
      if(name==="web-top30.json"){
        let live=null;
        try{live=await loadRadar(env.MARKS_DB);}catch(error){console.warn("TT_V2_RADAR_NOT_READY",String(error));}
        const raw=JSON.parse(body);
        const view=await mergeEditorialRadar(raw,live);
        // Aplicar el mismo bloqueo que verá V1 incluso si GitHub aún no ha
        // procesado la solicitud RE. Así no reaparecen imágenes antiguas.
        try{
          const flags=await publicEditorialOverrides(env);
          for(const row of view.items){
            const preference=flags.visibility.find(x=>x.trend_id===row.trend_id&&x.revision===row.revision);
            // No image appears in V1 or RSS until the owner enables Mostrar Imagen.
            row.public_image_visible=preference?.visible===1;
            row.image_sensitivity_default=sensitiveEditorial(row);
            if(flags.re.some(x=>x.trend_id===row.trend_id&&x.base_revision===row.revision)){
              row.re_in_progress=true;row.image_available=false;row.explanation="";
            }
            if(flags.suppressed.some(x=>x.trend_id===row.trend_id&&x.revision===row.revision)){
              row.image_suppressed=true;row.image_available=false;
            }
          }
        }catch(error){console.warn("TT_V2_IMAGE_FLAGS_UNAVAILABLE",String(error));}
        if(!live) {
          view.radar_source="github_fallback";
          const age=(Date.now()-Date.parse(raw.captured_at))/60000;
          if(age>25)view.radar_warning="Radar desactualizado: Cloudflare todavía no ha guardado su primera captura programada.";
        }
        if(live&&radarAgeMinutes(live)>22&&ctx?.waitUntil){
          // Recovery only if the previous full 15m window has been missed.
          // No extra scheduled executions and no dependency on Windows.
          ctx.waitUntil(captureRadar(env.MARKS_DB).then(async snapshot=>{
            const recovered=await mergeEditorialRadar({items:[]},snapshot,Date.parse(snapshot.captured_at));
            await expireTrendMarksOnce(env.MARKS_DB,recovered);
          }).catch(e=>console.error("TT_V2_RADAR_RECOVERY_FAILED",String(e))));
        }
        // Reconcile newly observed complete rankings, including GitHub fallback,
        // without delaying rendering or adding a new scheduled task.
        if(ctx?.waitUntil&&view.radar_source!=="cloudflare_cron_15m"){
          ctx.waitUntil(expireTrendMarksOnce(env.MARKS_DB,view).catch(error=>console.warn("TT_V2_R_MARK_EXPIRY_PENDING",String(error))));
        }
        try{await projectTrendDelays(env,view);}catch{view.delay_enabled=false;view.delay_unavailable=true;}
        return json(view);
      }
      return result(body,200,{"Content-Type":"application/json; charset=utf-8"});
    }
    if (url.pathname.startsWith("/api/")) return json({error:"action_not_enabled"},503);
    if (request.method !== "GET" && request.method !== "HEAD") return json({error:"method_not_allowed"},405);
    const response=await env.ASSETS.fetch(request);
    const h=new Headers(response.headers);
    Object.entries(headers()).forEach(([key,value])=>h.set(key,value));
    h.set("Content-Security-Policy","default-src 'self'; img-src 'self' data: blob: https://ttactualidad.rainyraven22.chatgpt.site; connect-src 'self' blob: https://ttactualidad.rainyraven22.chatgpt.site; script-src 'self' 'unsafe-inline'; style-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'");
    return new Response(response.body,{status:response.status,headers:h});
  }
};

