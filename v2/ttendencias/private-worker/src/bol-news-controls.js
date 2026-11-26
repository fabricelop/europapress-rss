// BOL evolution orders. Separate from R, PU and SUPRIMIR; only the
// authoritative original Worker may store them. No trigger or deployment here.
const ID=/^ttn2-[a-f0-9]{24}$/;
const KEY=/^[a-z0-9][a-z0-9-]{9,119}$/;
const UUID=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
const active=new Set(["queued","running","incident"]);
const ready=new WeakSet();
export function evolutionEnabled(env){return env?.BOL_EVOLUTION_ENABLED==="YES"&&env?.BOL_NEWS_CONTROLS_ENABLED==="YES";}
const validDate=v=>typeof v==="string"&&Number.isFinite(Date.parse(v));
export function validBolOrder(order){
 return !!order&&ID.test(order.event_id||"")&&KEY.test(order.story_key||"")&&
 UUID.test(order.order_id||"")&&["rewrite","defer"].includes(order.kind)&&
 ["queued","running","incident","done"].includes(order.state)&&
 validDate(order.base_verified_at)&&validDate(order.requested_at);
}
export function bolOrderProjection(rows,orders){
 const byId=new Map(orders.filter(validBolOrder).map(x=>[x.event_id,x]));
 return rows.filter(row=>{
  const order=byId.get(row.id);
  // APLAZAR must not silently reappear on a cache refresh or failed pass.
  return !(row.origin==="trend_hourly"&&order?.kind==="defer"&&active.has(order.state));
 }).map(row=>{
  const order=byId.get(row.id);
  return order&&row.origin==="trend_hourly"&&active.has(order.state)?
   {...row,bol_order:{kind:order.kind,state:order.state,requested_at:order.requested_at}}:row;
 });
}
export function canCompleteBolOrder(order,row){
 return validBolOrder(order)&&["running","incident"].includes(order.state)&&
 row?.origin==="trend_hourly"&&row.id===order.event_id&&row.story_key===order.story_key&&
 validDate(row.verified_at)&&Date.parse(row.verified_at)>Date.parse(order.base_verified_at)&&
 Date.parse(row.verified_at)>=Date.parse(order.requested_at);
}
export async function bolOrderTable(db){
 if(!db)throw Error("BOL_CONTROL_STORAGE_UNAVAILABLE");
 if(ready.has(db))return;
 await db.prepare("CREATE TABLE IF NOT EXISTS bol_news_orders (event_id TEXT PRIMARY KEY,story_key TEXT NOT NULL,order_id TEXT NOT NULL UNIQUE,kind TEXT NOT NULL,state TEXT NOT NULL,base_verified_at TEXT NOT NULL,requested_at TEXT NOT NULL,ticket_id TEXT)").run();
 await db.prepare("CREATE INDEX IF NOT EXISTS idx_bol_orders_state ON bol_news_orders(state,kind,requested_at)").run();
 ready.add(db);
}
export async function readBolOrders(db){
 await bolOrderTable(db);
 const result=await db.prepare("SELECT event_id,story_key,order_id,kind,state,base_verified_at,requested_at FROM bol_news_orders WHERE state IN ('queued','running','incident')").all();
 const rows=result.results||[];
 if(rows.some(x=>!validBolOrder(x)))throw Error("BOL_CONTROL_INVALID");
 return rows;
}
export async function queueBolOrder(db,row,kind,expected,now=Date.now()){
 if(row?.origin!=="trend_hourly"||!ID.test(row.id||"")||!KEY.test(row.story_key||"")||
 !["rewrite","defer"].includes(kind)||!validDate(expected)||expected!==row.verified_at)
  return {ok:false,error:"bol_order_stale"};
 await bolOrderTable(db);
 const order={event_id:row.id,story_key:row.story_key,order_id:crypto.randomUUID(),
  kind,state:"queued",base_verified_at:row.verified_at,requested_at:new Date(now).toISOString()};
 // Published and permanently suppressed stories retain their original rules.
 // Compare the previous order atomically. A double click cannot enqueue twice.
 const saved=await db.prepare("INSERT INTO bol_news_orders(event_id,story_key,order_id,kind,state,base_verified_at,requested_at) SELECT ?,?,?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM news_master_flags WHERE event_id=? AND (suppressed_at IS NOT NULL OR published_at IS NOT NULL)) ON CONFLICT(event_id) DO UPDATE SET story_key=excluded.story_key,order_id=excluded.order_id,kind=excluded.kind,state=excluded.state,base_verified_at=excluded.base_verified_at,requested_at=excluded.requested_at,ticket_id=NULL WHERE bol_news_orders.state IN ('done','incident') RETURNING event_id,story_key,order_id,kind,state,base_verified_at,requested_at")
  .bind(order.event_id,order.story_key,order.order_id,order.kind,order.state,order.base_verified_at,order.requested_at,order.event_id).first();
 if(!saved)return {ok:false,error:"bol_order_already_active_or_blocked"};
 if(!validBolOrder(saved)||saved.order_id!==order.order_id)throw Error("BOL_CONTROL_RECEIPT_INVALID");
 return {ok:true,order:saved};
}
const unblocked="NOT EXISTS (SELECT 1 FROM news_master_flags f WHERE f.event_id=bol_news_orders.event_id AND (f.suppressed_at IS NOT NULL OR f.published_at IS NOT NULL))";
export async function pendingRewrites(db){
 await bolOrderTable(db);
 const row=await db.prepare("SELECT COUNT(*) AS n FROM bol_news_orders WHERE state='queued' AND kind='rewrite' AND "+unblocked).first();
 return Number(row?.n)||0;
}
export async function claimBolOrders(db,ticket,reason){
 if(!UUID.test(ticket))throw Error("BOL_CONTROL_TICKET_INVALID");
 await bolOrderTable(db);
 const onlyRewrite=reason==="rewrite"?" AND kind='rewrite'":"";
 const result=await db.prepare("UPDATE bol_news_orders SET state='running',ticket_id=? WHERE event_id IN (SELECT event_id FROM bol_news_orders WHERE state='queued'"+onlyRewrite+" AND "+unblocked+" ORDER BY CASE kind WHEN 'rewrite' THEN 0 ELSE 1 END,requested_at LIMIT 4) AND state='queued' RETURNING event_id,story_key,order_id,kind,state,base_verified_at,requested_at,ticket_id").bind(ticket).all();
 const rows=result.results||[];
 if(rows.some(x=>!validBolOrder(x)||x.ticket_id!==ticket))throw Error("BOL_CONTROL_CLAIM_INVALID");
 return rows;
}
export async function settleBolOrders(db,ticket,updatedIds,readArticle){
 await bolOrderTable(db);
 const result=await db.prepare("SELECT event_id,story_key,order_id,kind,state,base_verified_at,requested_at,ticket_id FROM bol_news_orders WHERE state='running' AND ticket_id=?").bind(ticket).all();
 const rows=result.results||[];
 const plan=[];
 for(const order of rows){
  if(!validBolOrder(order)||order.ticket_id!==ticket)throw Error("BOL_CONTROL_CLAIM_INVALID");
  const article=updatedIds.includes(order.event_id)?await readArticle(order.event_id):null;
  const next=canCompleteBolOrder(order,article)?"done":order.kind==="defer"?"queued":"incident";
  plan.push(db.prepare("UPDATE bol_news_orders SET state=?,ticket_id=NULL WHERE event_id=? AND order_id=? AND ticket_id=? AND state='running'").bind(next,order.event_id,order.order_id,ticket));
 }
 if(plan.length)await db.batch(plan);
}
