import {transitionDelay,DELAY_EDITORIAL_HINT} from "./trend-delay-contract.js";
const ID=/^trv2-[a-f0-9]{24}$/;
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const ready=new WeakSet();
export const delayEnabled=env=>env.TREND_DELAY_ENABLED==="YES";
const iso=v=>{const d=Date.parse(v);return Number.isFinite(d)?new Date(d).toISOString():null;};
const columns="trend_id,base_revision,entered_top30_at,until_at,state,request_id";
const active="state IN ('WAITING','DUE')";
const exact=(row,item)=>!!row&&!!item&&row.trend_id===item.trend_id&&row.base_revision===item.revision&&iso(row.entered_top30_at)===iso(item.entered_top30_at);
async function table(db){
 if(ready.has(db))return;
 await db.prepare("CREATE TABLE IF NOT EXISTS trend_delay_v1(trend_id TEXT PRIMARY KEY,base_revision INTEGER NOT NULL,entered_top30_at TEXT NOT NULL,until_at TEXT NOT NULL,state TEXT NOT NULL,request_id TEXT NOT NULL UNIQUE,updated_at TEXT NOT NULL)").run();
 await db.prepare("CREATE INDEX IF NOT EXISTS trend_delay_v1_state ON trend_delay_v1(state,until_at)").run();
 await db.prepare("CREATE TABLE IF NOT EXISTS trend_delay_leases_v1(trend_id TEXT NOT NULL,kind TEXT NOT NULL,revision INTEGER NOT NULL,token TEXT NOT NULL UNIQUE,expires_at TEXT NOT NULL,PRIMARY KEY(trend_id,kind))").run();
 // R and PU both write red_marks. Cancel an unexecuted DELAY atomically;
 // an unrelated later unmark never restores a cancelled delay.
 for(const operation of ["INSERT","UPDATE"]){
  await db.prepare("CREATE TRIGGER IF NOT EXISTS trend_delay_r_"+operation.toLowerCase()+" AFTER "+operation+" ON red_marks BEGIN UPDATE trend_delay_v1 SET state='CANCELLED',updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE trend_id=NEW.trend_id AND "+active+" AND julianday(NEW.entered_top30_at)>=julianday(entered_top30_at); END").run();
 }
 ready.add(db);
}
async function activeRows(db){
 await table(db);
 return (await db.prepare("SELECT "+columns+" FROM trend_delay_v1 WHERE "+active+" LIMIT 60").all()).results||[];
}
export async function trendDelayBlocks(env,id,revision){
 if(!delayEnabled(env))return false;
 await table(env.MARKS_DB);
 return !!await env.MARKS_DB.prepare("SELECT trend_id FROM trend_delay_v1 WHERE trend_id=? AND "+active+" AND (state='WAITING' OR base_revision>=?)").bind(id,revision).first();
}
export async function reconcileTrendDelays(env,items,{now=Date.now(),advance=false}={}){
 if(!delayEnabled(env))return [];
 const db=env.MARKS_DB,rows=await activeRows(db);
 if(!rows.length)return [];
 // Never cancel on partial/unavailable observations.
 if(!Array.isArray(items)||items.length!==30||new Set(items.map(x=>x.trend_id)).size!==30||items.some(x=>!ID.test(x.trend_id||"")||!iso(x.entered_top30_at)))return rows;
 const byId=new Map(items.map(x=>[x.trend_id,x])),stamp=new Date(now).toISOString(),writes=[];
 for(const row of rows){
  const item=byId.get(row.trend_id);
  if(!exact(row,item)){
   if(item&&iso(item.entered_top30_at)===iso(row.entered_top30_at)&&item.revision<row.base_revision)continue;
   // A due revision is complete as a request once the exact next revision
   // has been observed. Old text/image remain in the queue's previous fields.
   const state=row.state==="DUE"&&item&&iso(item.entered_top30_at)===iso(row.entered_top30_at)&&item.revision===row.base_revision+1?"APPLIED":"CANCELLED";
   writes.push(db.prepare("UPDATE trend_delay_v1 SET state=?,updated_at=? WHERE request_id=? AND state=?").bind(state,stamp,row.request_id,row.state));
  }else if(advance&&row.state==="WAITING"&&Date.parse(row.until_at)<=now){
   writes.push(db.prepare("UPDATE trend_delay_v1 SET state='DUE',updated_at=? WHERE request_id=? AND state='WAITING' AND until_at<=?").bind(stamp,row.request_id,stamp));
  }
 }
 if(writes.length)await db.batch(writes);
 return writes.length?activeRows(db):rows;
}
export async function projectTrendDelays(env,view){
 if(!delayEnabled(env))return view;
 const rows=await activeRows(env.MARKS_DB),byId=new Map(rows.map(x=>[x.trend_id,x]));
 view.delay_enabled=true;
 for(const item of view.items){
  const row=byId.get(item.trend_id);
  if(exact(row,item))item.delay={state:row.state,until:row.until_at,request_id:row.request_id};
 }
 return view;
}
export async function trendDelayUser(request,env,{json,sameOrigin,ranking,now=Date.now()}){
 if(!delayEnabled(env))return json({error:"delay_disabled"},403);
 if(request.method!=="POST"||!sameOrigin(request))return json({error:"method_not_allowed"},405);
 let body;try{const raw=await request.text();if(raw.length>1500)return json({error:"invalid_payload"},413);body=JSON.parse(raw);}catch{return json({error:"invalid_payload"},400);}
 const {trend_id,revision,action}=body||{},entry=iso(body?.entered_top30_at);
 if(!ID.test(trend_id||"")||!Number.isSafeInteger(revision)||revision<1||!entry||!["set","cancel","finish"].includes(action))return json({error:"invalid_identity"},400);
 try{
  const db=env.MARKS_DB;await table(db);
  const items=await ranking(),item=items.find(r=>r.trend_id===trend_id);
  if(!item||item.revision!==revision||iso(item.entered_top30_at)!==entry)return json({error:"trend_entry_changed"},409);
  const stamp=new Date(now).toISOString();
  if(action==="set"){
   const until=iso(body.until);
   const transition=transitionDelay({item:{...item,entered_top30_at:entry},action:"set",until,now,
    inProgress:item.status==="en_elaboracion"||item.re_in_progress===true||item.image_in_progress===true||item.status==="desestimada"});
   if(transition.state!=="DELAYED"||Date.parse(until)>now+7*86400000)return json({error:transition.state==="IN_PROGRESS"?"delay_in_progress":"delay_invalid_time"},409);
   const id=crypto.randomUUID();
   // This single write competes with the worker lease claim and R trigger.
   const saved=await db.prepare("INSERT INTO trend_delay_v1(trend_id,base_revision,entered_top30_at,until_at,state,request_id,updated_at) SELECT ?,?,?,?,'WAITING',?,? WHERE NOT EXISTS (SELECT 1 FROM trend_delay_leases_v1 WHERE trend_id=? AND expires_at>?) AND NOT EXISTS (SELECT 1 FROM red_marks WHERE trend_id=? AND julianday(entered_top30_at)>=julianday(?)) AND NOT EXISTS (SELECT 1 FROM re_requests WHERE trend_id=? AND base_revision=?) ON CONFLICT(trend_id) DO UPDATE SET base_revision=excluded.base_revision,entered_top30_at=excluded.entered_top30_at,until_at=excluded.until_at,state='WAITING',request_id=excluded.request_id,updated_at=excluded.updated_at WHERE trend_delay_v1.state IN ('CANCELLED','APPLIED') OR (trend_delay_v1.state='WAITING' AND trend_delay_v1.base_revision=excluded.base_revision AND trend_delay_v1.entered_top30_at=excluded.entered_top30_at) RETURNING "+columns).bind(trend_id,revision,entry,until,id,stamp,trend_id,stamp,trend_id,entry,trend_id,revision).first();
   if(!saved)return json({error:"delay_busy_or_marked"},409);
   await db.prepare("DELETE FROM trend_delay_v1 WHERE state IN ('CANCELLED','APPLIED') AND updated_at<?").bind(new Date(now-31*86400000).toISOString()).run().catch(()=>{});
   return json({ok:true,...saved},202);
  }
  if(!UUID.test(body.request_id||""))return json({error:"invalid_identity"},400);
  const state=action==="cancel"?"CANCELLED":"DUE";
  const saved=await db.prepare("UPDATE trend_delay_v1 SET state=?,updated_at=? WHERE trend_id=? AND base_revision=? AND entered_top30_at=? AND request_id=? AND state='WAITING' RETURNING "+columns).bind(state,stamp,trend_id,revision,entry,body.request_id).first();
  return saved?json({ok:true,...saved}):json({error:"delay_changed"},409);
 }catch{return json({error:"delay_unavailable"},503);}
}
export async function trendDelayMachine(request,env,{json,authorized,ranking,now=Date.now()}){
 if(request.method!=="POST")return json({error:"method_not_allowed"},405);
 try{if(!await authorized(request))return json({error:"unauthorized"},401);}catch{return json({error:"machine_auth_unavailable"},503);}
 if(!delayEnabled(env))return json({state:"DISABLED",delays:[]});
 let body;try{const raw=await request.text();if(raw.length>1500)return json({error:"invalid_payload"},413);body=JSON.parse(raw);}catch{return json({error:"invalid_payload"},400);}
 const db=env.MARKS_DB;
 try{
  await table(db);
  if(body.action==="poll"){
   let rows=await activeRows(db);
   // No extra GitHub request when there is no DELAY. Revalidate exact current
   // stay before any due request is exported to the Windows consumer.
   if(rows.length){
    // The D1 delay list is authoritative for blocking jobs. A temporarily
    // unavailable ranking must not stop unrelated editorial/image workers.
    // Do NOT export a due refresh until the exact Top30 stay is revalidated.
    let items;
    try{items=await ranking();}catch{items=null;}
    if(!Array.isArray(items)||items.length!==30||new Set(items.map(x=>x.trend_id)).size!==30||items.some(x=>!ID.test(x.trend_id||"")||!iso(x.entered_top30_at))){
      return json({state:"READY",ranking_state:"UNAVAILABLE",delays:rows.map(r=>({...r,state:"WAITING"}))});
    }
    rows=await reconcileTrendDelays(env,items,{now,advance:true});
   }
   return json({state:"READY",delays:rows.map(r=>({...r,...(r.state==="DUE"?{hints:DELAY_EDITORIAL_HINT}:{})}))});
  }
  if(!ID.test(body.trend_id||"")||!["text","image"].includes(body.kind)||!Number.isSafeInteger(body.revision)||body.revision<1)return json({error:"invalid_identity"},400);
  if(body.action==="lease"){
   const token=crypto.randomUUID(),stamp=new Date(now).toISOString(),expires=new Date(now+60*60000).toISOString();
   const saved=await db.prepare("INSERT INTO trend_delay_leases_v1(trend_id,kind,revision,token,expires_at) SELECT ?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM trend_delay_v1 WHERE trend_id=? AND "+active+" AND (state='WAITING' OR base_revision>=?)) ON CONFLICT(trend_id,kind) DO UPDATE SET revision=excluded.revision,token=excluded.token,expires_at=excluded.expires_at WHERE trend_delay_leases_v1.expires_at<=? RETURNING token").bind(body.trend_id,body.kind,body.revision,token,expires,body.trend_id,body.revision,stamp).first();
   if(!saved)return json({state:"BLOCKED"});
   return json({state:"LEASED",token:saved.token,expires_at:expires});
  }
  if(body.action==="release"&&UUID.test(body.token||"")){
   await db.prepare("DELETE FROM trend_delay_leases_v1 WHERE trend_id=? AND kind=? AND revision=? AND token=?").bind(body.trend_id,body.kind,body.revision,body.token).run();
   return json({state:"RELEASED"});
  }
  return json({error:"invalid_transition"},400);
 }catch{return json({error:"delay_unavailable"},503);}
}
