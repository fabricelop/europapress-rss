import {radarInvIdentity,validInvOrder,validateInvResult,projectRadarInv} from "./radar-inv-contract.js";
const ID=/^ttn2-[a-f0-9]{24}$/;
const UUID=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
const ready=new WeakSet();
export const radarInvEnabled=env=>env.RADAR_INV_ENABLED==="YES";
const unblocked="NOT EXISTS (SELECT 1 FROM news_master_flags f WHERE f.event_id=radar_inv_orders.event_id AND (f.suppressed_at IS NOT NULL OR f.published_at IS NOT NULL))";
const columns="event_id,request_id,base_verified_at,requested_at,state,result,result_at,started_at,error_code";
async function table(db){
 if(ready.has(db))return;
 await db.prepare("CREATE TABLE IF NOT EXISTS radar_inv_orders(event_id TEXT PRIMARY KEY,request_id TEXT NOT NULL UNIQUE,base_verified_at TEXT NOT NULL,requested_at TEXT NOT NULL,state TEXT NOT NULL,snapshot TEXT NOT NULL,started_at TEXT,claim_token TEXT,result TEXT,result_at TEXT,error_code TEXT)").run();
 await db.prepare("CREATE INDEX IF NOT EXISTS radar_inv_pending ON radar_inv_orders(state,requested_at)").run();
 await db.prepare("CREATE UNIQUE INDEX IF NOT EXISTS radar_inv_single_running ON radar_inv_orders(state) WHERE state='RUNNING'").run();
 ready.add(db);
}
async function rowByRequest(db,id){return db.prepare("SELECT "+columns+" FROM radar_inv_orders WHERE request_id=?").bind(id).first();}
const receipt=row=>({state:row.state,event_id:row.event_id,request_id:row.request_id,base_verified_at:row.base_verified_at,updated_at:row.result_at||null,publication_sent:false});
export async function radarInvPending(db,now=Date.now()){
 await table(db);
 const expiry=new Date(now-60*60000).toISOString();
 // A lost claim or crashed browser expires without automatic resend.
 const running=await db.prepare("SELECT request_id,started_at FROM radar_inv_orders WHERE state='RUNNING' LIMIT 1").first();
 if(running&&running.started_at>=expiry)return false;
 if(running)await db.prepare("UPDATE radar_inv_orders SET state='EXPIRED',error_code='lease_expired',claim_token=NULL WHERE request_id=? AND state='RUNNING' AND started_at<?").bind(running.request_id,expiry).run();
 const pending=await db.prepare("SELECT event_id FROM radar_inv_orders WHERE state='QUEUED' AND "+unblocked+" LIMIT 1").first();
 return !!pending;
}
export async function attachRadarInv(db,rows){
 await table(db);
 const ids=rows.filter(r=>radarInvIdentity(r)).map(r=>r.id);
 if(!ids.length)return rows;
 const found=await db.prepare("SELECT "+columns+" FROM radar_inv_orders WHERE event_id IN ("+ids.map(()=>"?").join(",")+")").bind(...ids).all();
 const byId=new Map((found.results||[]).map(r=>[r.event_id,r]));
 return rows.map(r=>projectRadarInv(r,byId.get(r.id)));
}
export async function radarInvUser(request,env,{json,sameOrigin,readRadar,now=Date.now()}){
 if(!radarInvEnabled(env))return json({error:"radar_inv_disabled"},403);
 if(request.method!=="POST"||!sameOrigin(request))return json({error:"method_not_allowed"},405);
 let data;try{const raw=await request.text();if(raw.length>1500)return json({error:"invalid_payload"},413);data=JSON.parse(raw);}catch{return json({error:"invalid_payload"},400);}
 if(!ID.test(data?.event_id||"")||typeof data.base_verified_at!=="string")return json({error:"invalid_identity"},400);
 try{
  let row;
  try{row=await readRadar(data.event_id);}
  catch{console.warn("TT_V2_INV_SOURCE_UNAVAILABLE");return json({error:"radar_inv_source_unavailable"},503);}
  const identity=radarInvIdentity(row);
  if(!identity||identity.base_verified_at!==data.base_verified_at)return json({error:"radar_inv_stale"},409);
  const db=env.MARKS_DB;await table(db);
  const snapshot=JSON.stringify({title:row.title,url:row.url,sources:row.sources.slice(0,12).map(s=>({source:String(s.source||"").slice(0,100),family:String(s.family||"").slice(0,100),title:String(s.title||"").slice(0,500),url:String(s.url||"").slice(0,1500)}))});
  const stamp=new Date(now).toISOString(),id=crypto.randomUUID();
  const saved=await db.prepare("INSERT INTO radar_inv_orders(event_id,request_id,base_verified_at,requested_at,state,snapshot) SELECT ?,?,?,?,'QUEUED',? WHERE NOT EXISTS (SELECT 1 FROM news_master_flags WHERE event_id=? AND (suppressed_at IS NOT NULL OR published_at IS NOT NULL)) ON CONFLICT(event_id) DO UPDATE SET request_id=excluded.request_id,base_verified_at=excluded.base_verified_at,requested_at=excluded.requested_at,state='QUEUED',snapshot=excluded.snapshot,started_at=NULL,claim_token=NULL,error_code=NULL WHERE radar_inv_orders.state IN ('PERSISTED','FAILED','EXPIRED') RETURNING "+columns).bind(row.id,id,row.verified_at,stamp,snapshot,row.id).first();
  if(!saved)return json({error:"radar_inv_busy_or_blocked"},409);
  // Prune old finished records only on explicit user operations, not a cron.
  await db.prepare("DELETE FROM radar_inv_orders WHERE requested_at<? AND state IN ('PERSISTED','FAILED','EXPIRED')").bind(new Date(now-31*86400000).toISOString()).run().catch(()=>{});
  return json({ok:true,...receipt(saved)},202);
 }catch{console.warn("TT_V2_INV_STORAGE_UNAVAILABLE");return json({error:"radar_inv_storage_unavailable"},503);}
}
export async function radarInvMachine(request,env,{json,authorized,readRadar,now=Date.now()}){
 if(!radarInvEnabled(env))return json({error:"radar_inv_disabled"},403);
 if(request.method!=="POST")return json({error:"method_not_allowed"},405);
 try{if(!await authorized(request))return json({error:"unauthorized"},401);}catch{return json({error:"machine_auth_unavailable"},503);}
 let data;try{const raw=await request.text();if(raw.length>24000)return json({error:"invalid_payload"},413);data=JSON.parse(raw);}catch{return json({error:"invalid_payload"},400);}
 const db=env.MARKS_DB;
 try{
  await table(db);
  if(data.action==="claim"){
   if(!await radarInvPending(db,now))return json({state:"IDLE"});
   const queued=await db.prepare("SELECT "+columns+" FROM radar_inv_orders WHERE state='QUEUED' AND "+unblocked+" ORDER BY requested_at LIMIT 1").first();
   if(!queued)return json({state:"IDLE"});
   const row=await readRadar(queued.event_id),identity=radarInvIdentity(row);
   if(!identity||identity.base_verified_at!==queued.base_verified_at){
    await db.prepare("UPDATE radar_inv_orders SET state='FAILED',error_code='source_changed' WHERE request_id=? AND state='QUEUED'").bind(queued.request_id).run();
    return json({state:"STALE",request_id:queued.request_id});
   }
   const token=crypto.randomUUID();
   const claim=await db.prepare("UPDATE radar_inv_orders SET state='RUNNING',started_at=?,claim_token=? WHERE request_id=? AND state='QUEUED' AND "+unblocked+" AND NOT EXISTS (SELECT 1 FROM radar_inv_orders WHERE state='RUNNING') RETURNING "+columns+",snapshot,claim_token").bind(new Date(now).toISOString(),token,queued.request_id).first();
   if(!claim)return json({state:"IDLE"});
   return json({...receipt(claim),claim_token:claim.claim_token,snapshot:JSON.parse(claim.snapshot)});
  }
  if(!UUID.test(data.request_id||""))return json({error:"invalid_identity"},400);
  const order=await rowByRequest(db,data.request_id);
  if(!order||!validInvOrder(order))return json({error:"request_not_current"},409);
  if(data.action==="status")return json(receipt(order));
  if(!UUID.test(data.claim_token||""))return json({error:"invalid_identity"},400);
  if(order.state==="PERSISTED"&&data.action==="finish")return json(receipt(order));
  if(order.state!=="RUNNING")return json({error:"request_not_current",state:order.state},409);
  const stamp=new Date(now).toISOString(),minStart=new Date(now-60*60000).toISOString();
  if(data.action==="fail"){
   const code=/^[A-Z_]{1,80}$/.test(data.code||"")?data.code:"INV_FAILED";
   const saved=await db.prepare("UPDATE radar_inv_orders SET state='FAILED',error_code=?,claim_token=NULL WHERE request_id=? AND state='RUNNING' AND claim_token=? RETURNING "+columns).bind(code,order.request_id,data.claim_token).first();
   return saved?json(receipt(saved)):json({error:"claim_rejected"},409);
  }
  if(data.action!=="finish")return json({error:"invalid_transition"},400);
  const result=validateInvResult(data.result,order);
  if(!result)return json({error:"invalid_inv_result"},400);
  const current=await readRadar(order.event_id),identity=radarInvIdentity(current);
  if(!identity||identity.base_verified_at!==order.base_verified_at)return json({error:"radar_inv_stale"},409);
  const saved=await db.prepare("UPDATE radar_inv_orders SET state='PERSISTED',result=?,result_at=?,claim_token=NULL,error_code=NULL WHERE request_id=? AND state='RUNNING' AND claim_token=? AND started_at>=? AND "+unblocked+" RETURNING "+columns).bind(JSON.stringify(result),stamp,order.request_id,data.claim_token,minStart).first();
  return saved?json(receipt(saved)):json({error:"claim_rejected"},409);
 }catch{return json({error:"radar_inv_unavailable"},503);}
}
