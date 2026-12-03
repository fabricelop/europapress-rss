import {radarInvEnabled,radarInvPending} from "./radar-inv.js";
// A single-owner manual queue. Only a human click can enqueue a bulletin;
// the Windows watcher polls cheaply, without starting editorial work by itself.
import {evolutionEnabled,pendingRewrites,claimBolOrders,settleBolOrders} from "./bol-news-controls.js";
import {newsMasterTable,currentBolArticle} from "./news-master.js";
const TREND=/^trv2-[a-f0-9]{24}$/;
const REPO="https://raw.githubusercontent.com/fabricelop/europapress-rss/feature/ttactualidad-v2-clean/";
const TOP=REPO+"v2/ttendencias/state/web-top30.json";
const COOLDOWN_MS=120000;
const SNAPSHOT_TTL_MS=60*60*1000;
const MAX_POST_CHARS=120000;
const MAX_SNAPSHOT_CHARS=80000;
let tableReady=false;
const machineCache=new Map();

export function validSelection(value){
 if(!Array.isArray(value)||value.length<1||value.length>30)return false;
 const seen=new Set();
 for(const item of value){
  if(!item||Object.keys(item).sort().join(",")!=="revision,trend_id"||
     !TREND.test(item.trend_id)||!Number.isSafeInteger(item.revision)||item.revision<1||
     seen.has(item.trend_id))return false;
  seen.add(item.trend_id);
 }
 return true;
}

export function selectionMatches(selection,top){
 if(!validSelection(selection)||!Array.isArray(top?.items)||top.items.length>30)return false;
 const current=new Map(top.items.map(row=>[row.trend_id,row]));
 if(current.size!==top.items.length)return false;
 return selection.every(item=>current.get(item.trend_id)?.revision===item.revision);
}

// The user chooses *trends*, not a future mutable Top30. Freeze trusted GitHub
// hints at click time so a revision/rank change before the Windows poll does
// not discard the whole bulletin. This data is never taken from the POST body.
export function freezeSelection(selection,top){
 const byId=new Map(top.items.map(row=>[row.trend_id,row]));
 return selection.map(item=>{
  const row=byId.get(item.trend_id);
  return {...item,snapshot:{
   rank:Number.isSafeInteger(row.rank)&&row.rank>=1&&row.rank<=30?row.rank:null,
   name:typeof row.name==="string"&&row.name.trim()?row.name.slice(0,150):item.trend_id,
   captured_at:typeof row.captured_at==="string"?row.captured_at.slice(0,100):null,
   explanation:row.status==="explicada"&&typeof row.explanation==="string"?
    row.explanation.slice(0,1500):""
  }};
 });
}

// The one BOL GET already made when opening the dialog becomes the owner of
// its Top30 snapshot. Its HMAC proves that every later selected ID/revision
// was in the authoritative GitHub Top30 at dialog-open time, even if the
// ranking changes before the human presses Generar. This needs no D1 writes,
// no new Cloudflare calls and no second GitHub fetch on signed POSTs.
function verifiedTop(top,now){
 if(!Array.isArray(top?.items)||top.items.length<1||top.items.length>30)return null;
 const seen=new Set(),items=[];
 for(const row of top.items){
  if(!row||!TREND.test(row.trend_id)||!Number.isSafeInteger(row.revision)||row.revision<1||
     seen.has(row.trend_id))return null;
  seen.add(row.trend_id);
  items.push({trend_id:row.trend_id,revision:row.revision,
   rank:Number.isSafeInteger(row.rank)&&row.rank>=1&&row.rank<=30?row.rank:null,
   name:typeof row.name==="string"&&row.name.trim()?row.name.slice(0,150):row.trend_id,
   captured_at:typeof row.captured_at==="string"?row.captured_at.slice(0,100):null,
   status:row.status==="explicada"?"explicada":"pendiente",
   explanation:row.status==="explicada"&&typeof row.explanation==="string"?
    row.explanation.slice(0,1500):""});
 }
 const snapshot={schema:1,issued_ms:now,items};
 return JSON.stringify(snapshot).length<=MAX_SNAPSHOT_CHARS?snapshot:null;
}

const encoder=new TextEncoder();
const signedText=snapshot=>"TTActualidad-BOL-snapshot-v1\n"+JSON.stringify(snapshot);
async function snapshotKey(secret){
 if(typeof secret!=="string"||secret.length<32)throw Error("BOL_SNAPSHOT_SECRET_MISSING");
 return crypto.subtle.importKey("raw",encoder.encode(secret),{name:"HMAC",hash:"SHA-256"},false,["sign","verify"]);
}
const hex=bytes=>[...new Uint8Array(bytes)].map(x=>x.toString(16).padStart(2,"0")).join("");
async function signSnapshot(snapshot,secret){
 return hex(await crypto.subtle.sign("HMAC",await snapshotKey(secret),encoder.encode(signedText(snapshot))));
}
async function verifySnapshot(snapshot,signature,secret,now){
 if(!snapshot||Object.keys(snapshot).sort().join(",")!=="issued_ms,items,schema"||
    snapshot.schema!==1||!Number.isSafeInteger(snapshot.issued_ms)||
    snapshot.issued_ms>now+30000||now-snapshot.issued_ms>SNAPSHOT_TTL_MS)return "snapshot_expired";
 if(!/^[a-f0-9]{64}$/.test(signature||"")||
    !verifiedTop(snapshot,snapshot.issued_ms)||
    JSON.stringify(snapshot).length>MAX_SNAPSHOT_CHARS)return "snapshot_invalid";
 const bytes=Uint8Array.from(signature.match(/.{2}/g),x=>parseInt(x,16));
 const valid=await crypto.subtle.verify("HMAC",await snapshotKey(secret),bytes,
                                      encoder.encode(signedText(snapshot)));
 return valid?null:"snapshot_invalid";
}

async function readTop(fetcher){
 const upstream=await fetcher(TOP,{headers:{Accept:"application/json"},cf:{cacheTtl:0}});
 if(!upstream.ok)throw Error("TOP_UNAVAILABLE");
 const raw=await upstream.text();
 if(raw.length>2500000)throw Error("TOP_UNAVAILABLE");
 const top=JSON.parse(raw);
 if(!verifiedTop(top,0))throw Error("TOP_UNAVAILABLE");
 return top;
}

async function table(db){
 if(!db)throw Error("MANUAL_BULLETIN_STORAGE_UNAVAILABLE");
 if(tableReady)return;
 await db.prepare("CREATE TABLE IF NOT EXISTS trend_manual_bulletin (slot INTEGER PRIMARY KEY CHECK(slot=1), request_id TEXT NOT NULL, state TEXT NOT NULL, selected TEXT NOT NULL, requested_ms INTEGER NOT NULL, started_ms INTEGER, finished_ms INTEGER, result TEXT, created INTEGER)").run();
 tableReady=true;
}

async function current(db){
 return db.prepare("SELECT request_id,state,selected,requested_ms,started_ms,finished_ms,result,created FROM trend_manual_bulletin WHERE slot=1").first();
}

export const autoAvailable=env=>env?.BOL_AUTO_ENABLED==="YES"&&env?.BOL_EVOLUTION_ENABLED==="YES";
export function decodeTicket(raw){
 const value=JSON.parse(raw);
 if(Array.isArray(value))return {selected:value,mode:"manual"};
 if(value?.schema===2&&value.mode==="auto"&&["hourly","five_new","rewrite"].includes(value.reason)&&Array.isArray(value.selected))
  return {selected:value.selected,mode:"auto",reason:value.reason};
 throw Error("BOL_TICKET_INVALID");
}
export function automaticSelection(top,requestedCapture,now){
 const captured=Date.parse(top?.captured_at);
 if(!Number.isFinite(captured)||captured!==Date.parse(requestedCapture)||captured>now+30000||now-captured>20*60000||
    !Array.isArray(top.items)||top.items.length!==30)return null;
 const ranks=new Set(top.items.map(x=>x?.rank));
 const ids=top.items.map(x=>({trend_id:x?.trend_id,revision:x?.revision}));
 if(ranks.size!==30||!top.items.every(x=>Number.isSafeInteger(x?.rank)&&x.rank>=1&&x.rank<=30)||!validSelection(ids))return null;
 const selection=top.items.filter(x=>x.status==="explicada"&&typeof x.explanation==="string"&&x.explanation.trim())
  .map(x=>({trend_id:x.trend_id,revision:x.revision}));
 if(!validSelection(selection))return null;
 return freezeSelection(selection,top);
}
async function enqueueAutomatic(db,data,top,now){
 const selected=automaticSelection(top,data.captured_at,now);
 if(!selected)return {error:"auto_snapshot_outdated"};
 await db.prepare("CREATE TABLE IF NOT EXISTS bol_auto_receipts (request_id TEXT PRIMARY KEY,reason TEXT NOT NULL,requested_ms INTEGER NOT NULL)").run();
 const stored=JSON.stringify({schema:2,mode:"auto",reason:data.reason,selected});
 // One D1 transaction reserves the same singleton slot as the manual button
 // and writes a durable dedupe receipt. Manual/automatic cannot both win.
 await db.batch([
  db.prepare("INSERT INTO trend_manual_bulletin(slot,request_id,state,selected,requested_ms) SELECT 1,?,'QUEUED',?,? WHERE NOT EXISTS (SELECT 1 FROM bol_auto_receipts WHERE request_id=?) ON CONFLICT(slot) DO UPDATE SET request_id=excluded.request_id,state='QUEUED',selected=excluded.selected,requested_ms=excluded.requested_ms,started_ms=NULL,finished_ms=NULL,result=NULL,created=NULL WHERE trend_manual_bulletin.state IN ('DONE','NO_NEWS','INCIDENT') AND trend_manual_bulletin.requested_ms<?")
   .bind(data.request_id,stored,now,data.request_id,now-COOLDOWN_MS),
  db.prepare("INSERT INTO bol_auto_receipts(request_id,reason,requested_ms) SELECT request_id,?,requested_ms FROM trend_manual_bulletin WHERE slot=1 AND request_id=? ON CONFLICT(request_id) DO NOTHING")
   .bind(data.reason,data.request_id)
 ]);
 const row=await current(db);
 if(row?.request_id!==data.request_id){
  const previous=await db.prepare("SELECT request_id FROM bol_auto_receipts WHERE request_id=?").bind(data.request_id).first();
  return {error:previous?"auto_ticket_already_recorded":"bulletin_already_requested",...publicStatus(row)};
 }
 const ticket=decodeTicket(row.selected);
 if(ticket.mode!=="auto"||ticket.reason!==data.reason)return {error:"auto_ticket_identity_mismatch"};
 return {ok:true,...publicStatus(row)};
}

const reportReady=new WeakSet();
const CODE=/^[A-Z][A-Z0-9_]{0,99}$/;
export function validatedRunReport(data,ticket){
 const ids=data.updated_ids||[],groups=data.incidents||[];
 if(!Array.isArray(ids)||ids.length>4||new Set(ids).size!==ids.length||ids.some(x=>typeof x!=="string"||!/^ttn2-[a-f0-9]{24}$/.test(x))||
    !Number.isSafeInteger(data.created)||data.created<0||data.created+ids.length>4||
    !Array.isArray(groups)||groups.length>8)return null;
 const names=new Map(ticket.selected.map(x=>[x.trend_id,x.snapshot?.name||x.trend_id]));
 const incidents=[];
 for(const group of groups){
  if(!group||!CODE.test(group.code||"")||!["article_group","unattributed"].includes(group.scope)||!Array.isArray(group.trend_ids)||group.trend_ids.length>30||
    group.trend_ids.some(x=>typeof x!=="string"||!TREND.test(x)))return null;
  const unique=[...new Set(group.trend_ids)];
  incidents.push({code:group.code,scope:group.scope,trend_ids:unique,trend_names:unique.map(id=>names.get(id)||id)});
 }
 const code=typeof data.code==="string"&&CODE.test(data.code)?data.code:null;
 return {created:data.created,updated:ids.length,updated_ids:ids,incidents,
   general_incident:data.result==="INCIDENT"&&!incidents.length?(code||"BOL_RUN_FAILED"):null};
}
async function reportTable(db){
 if(reportReady.has(db))return;
 await db.prepare("CREATE TABLE IF NOT EXISTS bol_run_reports (request_id TEXT PRIMARY KEY,body TEXT NOT NULL)").run();
 reportReady.add(db);
}
async function saveRunReport(db,id,report){
 await reportTable(db);
 const body=JSON.stringify(report);
 await db.prepare("INSERT INTO bol_run_reports(request_id,body) VALUES(?,?) ON CONFLICT(request_id) DO NOTHING").bind(id,body).run();
 const stored=await db.prepare("SELECT body FROM bol_run_reports WHERE request_id=?").bind(id).first();
 if(stored?.body!==body)throw Error("BOL_REPORT_RECEIPT_MISMATCH");
}
async function readRunReport(db,row){
 if(!row||!["DONE","NO_NEWS","INCIDENT"].includes(row.state))return null;
 await reportTable(db);
 const record=await db.prepare("SELECT body FROM bol_run_reports WHERE request_id=?").bind(row.request_id).first();
 return record?JSON.parse(record.body):null;
}
export function publicStatus(row){
 if(!row)return {state:"IDLE",selected_count:0};
 let selected=[];try{selected=decodeTicket(row.selected).selected;}catch{}
 const date=ms=>Number.isSafeInteger(ms)&&ms>0?new Date(ms).toISOString():null;
 return {state:row.state,request_id:row.request_id,selected_count:selected.length,
  requested_at:date(row.requested_ms),started_at:date(row.started_ms),
  finished_at:date(row.finished_ms),result:row.result||null,
  created:Number.isSafeInteger(row.created)?row.created:null};
}

export async function userBulletin(request,env,{json,sameOrigin,fetcher=fetch,clock=Date.now}={}){
 if(request.method!=="GET"&&request.method!=="POST")return json({error:"method_not_allowed"},405);
 if(request.method==="POST"&&(!sameOrigin(request)||Number(request.headers.get("content-length")||0)>MAX_POST_CHARS))
  return json({error:"invalid_request"},403);
 try{
  await table(env.MARKS_DB);
  if(request.method==="GET"){
   const row=await current(env.MARKS_DB);
   const state=publicStatus(row);
   const report=env.BOL_EVOLUTION_ENABLED==="YES"?await readRunReport(env.MARKS_DB,row):null;
   let top;try{top=await readTop(fetcher);}catch{return json({error:"top30_unavailable"},503);}
   const snapshot=verifiedTop(top,clock());
   return json({...state,snapshot,snapshot_signature:await signSnapshot(snapshot,env.SESSION_SECRET),...(report?{report}: {})});
  }
  let body;
  try{
   const raw=await request.text();
   if(raw.length>MAX_POST_CHARS)return json({error:"invalid_request"},413);
   body=JSON.parse(raw);
  }catch{return json({error:"invalid_selection"},400);}
  if(!validSelection(body?.selected))return json({error:"invalid_selection"},400);
  let top;
  if(body.snapshot!==undefined||body.snapshot_signature!==undefined){
   const problem=await verifySnapshot(body.snapshot,body.snapshot_signature,env.SESSION_SECRET,clock());
   if(problem)return json({error:problem},409);
   top=body.snapshot;
  }else{
   // Compatibility for an already-open older mobile tab. It stays strict;
   // new clients send the verified snapshot and do not fetch current Top30.
   try{top=await readTop(fetcher);}catch{return json({error:"top30_unavailable"},503);}
  }
  if(!selectionMatches(body.selected,top))return json({error:"selection_outdated"},409);
  const now=clock(),id=crypto.randomUUID(),stored=JSON.stringify(freezeSelection(body.selected,top));
  const saved=await env.MARKS_DB.prepare(
   "INSERT INTO trend_manual_bulletin(slot,request_id,state,selected,requested_ms) VALUES(1,?,'QUEUED',?,?) " +
   "ON CONFLICT(slot) DO UPDATE SET request_id=excluded.request_id,state='QUEUED',selected=excluded.selected,requested_ms=excluded.requested_ms,started_ms=NULL,finished_ms=NULL,result=NULL,created=NULL " +
   "WHERE trend_manual_bulletin.state IN ('DONE','NO_NEWS','INCIDENT') AND trend_manual_bulletin.requested_ms<? " +
   "RETURNING request_id,state,selected,requested_ms,started_ms,finished_ms,result,created"
  ).bind(id,stored,now,now-COOLDOWN_MS).first();
  if(!saved)return json({error:"bulletin_already_requested",...publicStatus(await current(env.MARKS_DB))},409);
  return json({ok:true,...publicStatus(saved)},202);
 }catch{return json({error:"bulletin_control_unavailable"},503);}
}

export async function ownerMachineAuthorized(request,{fetcher=fetch,clock=Date.now}={}){
 const auth=request.headers.get("authorization")||"";
 if(!/^Bearer [A-Za-z0-9_.-]{20,512}$/.test(auth))return false;
 const hash=[...new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(auth)))].map(n=>n.toString(16).padStart(2,"0")).join("");
 if((machineCache.get(hash)||0)>clock())return true;
 // GitHub ownership verification must not hold a Windows poll open until its
 // own HTTP timeout. Cache a successful validation, never a failed one.
 const response=await fetcher("https://api.github.com/user",{
  headers:{Authorization:auth,Accept:"application/vnd.github+json","User-Agent":"TTActualidadBOL-Windows"},
  signal:AbortSignal.timeout(6000)
 });
 if(!response.ok)return false;
 const user=await response.json();
 if(user.id!==7257052||user.login!=="fabricelop")return false;
 if(machineCache.size>20)machineCache.clear();
 machineCache.set(hash,clock()+300000);
 return true;
}

export async function machineBulletin(request,env,{json,fetcher=fetch,clock=Date.now}={}){
 if(request.method!=="GET"&&request.method!=="POST")return json({error:"method_not_allowed"},405);
 try{if(!await ownerMachineAuthorized(request,{fetcher,clock}))return json({error:"unauthorized"},401);}
 catch{return json({error:"machine_auth_unavailable"},503);}
 try{
  await table(env.MARKS_DB);
  if(request.method==="GET"){
   const row=await current(env.MARKS_DB);
   const ticket=row?.state==="QUEUED"?decodeTicket(row.selected):{selected:[],mode:"manual"};
   const controls=evolutionEnabled(env);
   let rewrites=0;
   if(controls){await newsMasterTable(env.MARKS_DB);rewrites=await pendingRewrites(env.MARKS_DB);}
   return json({...publicStatus(row),selected:ticket.selected,mode:ticket.mode,
    ...(ticket.reason?{reason:ticket.reason}:{}),auto_available:autoAvailable(env),evolution_enabled:env.BOL_EVOLUTION_ENABLED==="YES",
    pending_rewrites:rewrites,...(radarInvEnabled(env)?{radar_inv_pending:await radarInvPendingSafe(env)}:{})});
  }
  if(Number(request.headers.get("content-length")||0)>12000)return json({error:"invalid_payload"},413);
  let data;try{const raw=await request.text();if(raw.length>12000)return json({error:"invalid_payload"},413);data=JSON.parse(raw);}catch{return json({error:"invalid_payload"},400);}
  if(!/^[0-9a-f-]{36}$/.test(data?.request_id||""))return json({error:"invalid_identity"},400);
  const now=clock();let updated,orders=[];
  if(data.action==="queue_auto"){
   if(!autoAvailable(env)||data.protocol!==2||!["hourly","five_new","rewrite"].includes(data.reason)||
      !/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(data.request_id))
    return json({error:"auto_disabled_or_invalid"},403);
   if(data.reason==="rewrite"){
    if(!evolutionEnabled(env))return json({error:"auto_disabled_or_invalid"},403);
    await newsMasterTable(env.MARKS_DB);
    if(!await pendingRewrites(env.MARKS_DB))return json({error:"auto_snapshot_outdated"},409);
   }
   let top;try{top=await readTop(fetcher);}catch{return json({error:"top30_unavailable"},503);}
   const result=await enqueueAutomatic(env.MARKS_DB,data,top,now);
   return json(result,result.ok?202:409);
  }
  if(data.action==="start"){
   const before=await current(env.MARKS_DB);
   if(before?.request_id===data.request_id&&((decodeTicket(before.selected).mode==="auto"&&!autoAvailable(env))||(env.BOL_EVOLUTION_ENABLED==="YES"||decodeTicket(before.selected).mode==="auto")&&data.protocol!==2))
    return json({error:"auto_protocol_required"},403);
   updated=await env.MARKS_DB.prepare("UPDATE trend_manual_bulletin SET state='RUNNING',started_ms=? WHERE slot=1 AND request_id=? AND state='QUEUED' RETURNING request_id,state,selected,requested_ms,started_ms,finished_ms,result,created")
    .bind(now,data.request_id).first();
   if(updated&&evolutionEnabled(env)){
    await newsMasterTable(env.MARKS_DB);
    orders=await claimBolOrders(env.MARKS_DB,data.request_id,decodeTicket(updated.selected).reason);
   }
  }else if(data.action==="finish"&&["PERSISTED","RECOVERED","NO_NEWS","NO_EXPLAINED_TRENDS","INCIDENT"].includes(data.result)
     &&Number.isSafeInteger(data.created)&&data.created>=0&&data.created<=4){
   const state=data.result==="INCIDENT"?"INCIDENT":data.result.startsWith("NO_")?"NO_NEWS":"DONE";
   if(env.BOL_EVOLUTION_ENABLED==="YES"){
    const before=await current(env.MARKS_DB);
    if(before?.request_id!==data.request_id||before.state!=="RUNNING")return json({error:"request_not_current"},409);
    const report=validatedRunReport(data,decodeTicket(before.selected));
    if(data.protocol!==2||!report)return json({error:"invalid_payload"},400);
    if(evolutionEnabled(env))await settleBolOrders(env.MARKS_DB,data.request_id,report.updated_ids,id=>currentBolArticle(id,fetcher));
    await saveRunReport(env.MARKS_DB,data.request_id,report);
   }
   updated=await env.MARKS_DB.prepare("UPDATE trend_manual_bulletin SET state=?,finished_ms=?,result=?,created=? WHERE slot=1 AND request_id=? AND state='RUNNING' RETURNING request_id,state,selected,requested_ms,started_ms,finished_ms,result,created")
    .bind(state,now,data.result,data.created,data.request_id).first();
  }else if(data.action==="expire"){
   if(evolutionEnabled(env)){
    const before=await current(env.MARKS_DB);
    if(before?.request_id!==data.request_id||before.state!=="RUNNING"||before.started_ms>=now-3600000)return json({error:"request_not_current"},409);
    await settleBolOrders(env.MARKS_DB,data.request_id,[],async()=>null);
   }
   // A crashed Windows watcher cannot hold the one-slot queue indefinitely.
   // Never restart ChatGPT automatically; only release after its 45m limit.
   updated=await env.MARKS_DB.prepare("UPDATE trend_manual_bulletin SET state='INCIDENT',finished_ms=?,result='WATCHER_TIMEOUT',created=0 WHERE slot=1 AND request_id=? AND state='RUNNING' AND started_ms<? RETURNING request_id,state,selected,requested_ms,started_ms,finished_ms,result,created")
    .bind(now,data.request_id,now-3600000).first();
  }else{return json({error:"invalid_transition"},400);}
  if(!updated)return json({error:"request_not_current"},409);
  return json({ok:true,...publicStatus(updated),...(data.action==="start"&&evolutionEnabled(env)?{orders}: {})});
 }catch{return json({error:"bulletin_control_unavailable"},503);}
}

async function radarInvPendingSafe(env){try{await newsMasterTable(env.MARKS_DB);return await radarInvPending(env.MARKS_DB);}catch{return false;}}
