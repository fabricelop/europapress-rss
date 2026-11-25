import test from "node:test";
import assert from "node:assert/strict";
import {bolOrderProjection,canCompleteBolOrder,validBolOrder,queueBolOrder,evolutionEnabled,pendingRewrites,claimBolOrders,settleBolOrders,readBolOrders} from "../src/bol-news-controls.js";
import {projectMaster,actOnMaster} from "../src/news-master.js";
const base="2026-11-25T10:00:00.000Z", requested="2026-11-25T10:05:00.000Z", updated="2026-11-25T10:20:00.000Z";
const id="ttn2-"+"a".repeat(24),key="test-story-same-event-20261125";
const row={id,story_key:key,origin:"trend_hourly",title:"Noticia suficientemente larga de prueba",verified_at:base,sources:[]};
const order={event_id:id,story_key:key,order_id:"1".repeat(8)+"-"+"2".repeat(4)+"-"+"3".repeat(4)+"-"+"4".repeat(4)+"-"+"5".repeat(12),kind:"rewrite",state:"queued",base_verified_at:base,requested_at:requested};
test("control state is off by default, never changes legacy behavior",()=>{
 assert.equal(evolutionEnabled({}),false);
 assert.equal(evolutionEnabled({BOL_EVOLUTION_ENABLED:"YES"}),false);
 assert.equal(evolutionEnabled({BOL_EVOLUTION_ENABLED:"YES",BOL_NEWS_CONTROLS_ENABLED:"YES"}),true);
 const master={items:[row]};
 assert.equal(projectMaster(master,[],undefined,{orders:[{...order,kind:"defer"}]}).total,1);
});
test("rewrite stays visible privately while defer hides from both views",()=>{
 assert.ok(validBolOrder(order));
 const master={items:[row]};
 const privateView=projectMaster(master,[],undefined,{orders:[order],controlsEnabled:true,privateView:true});
 assert.equal(privateView.total,1);
 assert.equal(privateView.items[0].bol_order.state,"queued");
 assert.equal(projectMaster(master,[],undefined,{orders:[order],controlsEnabled:true}).items[0].bol_order,undefined);
 const defer={...order,kind:"defer"};
 assert.equal(projectMaster(master,[],undefined,{orders:[defer],controlsEnabled:true}).total,0);
 assert.equal(projectMaster(master,[],undefined,{orders:[{...defer,state:"incident"}],controlsEnabled:true,privateView:true}).total,0);
 assert.equal(projectMaster(master,[],undefined,{orders:[{...defer,state:"done"}],controlsEnabled:true}).total,1);
 assert.equal(projectMaster(master,[{event_id:id,suppressed_at:base}],undefined,{orders:[order],controlsEnabled:true}).total,0);
});
test("order completion requires exact story and a verified newer row after request",()=>{
 const running={...order,state:"running"};
 assert.equal(canCompleteBolOrder(running,row),false);
 assert.equal(canCompleteBolOrder(running,{...row,verified_at:updated}),true);
 assert.equal(canCompleteBolOrder(running,{...row,verified_at:updated,story_key:"different-story-key"}),false);
 assert.equal(canCompleteBolOrder(order,{...row,verified_at:updated}),false);
 assert.equal(canCompleteBolOrder(running,{...row,verified_at:"2026-11-25T10:04:00.000Z"}),false);
});
test("queue validates current version and does not duplicate requests",async()=>{
 let stored=null;
 const db={prepare(sql){return {
  async run(){return {success:true};},
  bind(...a){return {async first(){
   assert.match(sql,/NOT EXISTS/);assert.match(sql,/WHERE bol_news_orders.state IN/);
   if(stored)return null;
   stored={event_id:a[0],story_key:a[1],order_id:a[2],kind:a[3],state:a[4],base_verified_at:a[5],requested_at:a[6]};
   return stored;
  }};}
 };}};
 assert.equal((await queueBolOrder(db,row,"defer","wrong")).error,"bol_order_stale");
 const result=await queueBolOrder(db,row,"defer",base,Date.parse(requested));
 assert.equal(result.ok,true);
 assert.equal(result.order.kind,"defer");
 assert.equal((await queueBolOrder(db,row,"rewrite",base,Date.parse(requested))).ok,false);
});
test("feature disabled rejects new control even from an authenticated origin",async()=>{
 const r=await actOnMaster({method:"POST",headers:new Headers(),json:async()=>({id,action:"defer",verified_at:base})},{},{json:(body,status=200)=>({body,status}),sameOrigin:()=>true});
 assert.equal(r.status,400);
});

test("real SQLite control lifecycle requires a claimed order and verified newer content",{skip:Number(process.versions.node.split(".")[0])<22},async()=>{
 const {DatabaseSync}=await import("node:sqlite");
 const sql=new DatabaseSync(":memory:");
 const db={prepare(statement){
  let args=[];const q={bind(...a){args=a;return q;},async run(){return sql.prepare(statement).run(...args);},async first(){return sql.prepare(statement).get(...args)||null;},async all(){return {results:sql.prepare(statement).all(...args)};}};return q;
 },async batch(statements){sql.exec("BEGIN");try{for(const s of statements)await s.run();sql.exec("COMMIT");}catch(e){sql.exec("ROLLBACK");throw e;}}};
 try{
  sql.exec("CREATE TABLE news_master_flags(event_id TEXT PRIMARY KEY,suppressed_at TEXT,published_at TEXT)");
  const ticket="12345678-1234-1234-1234-123456789abc";
  assert.ok((await queueBolOrder(db,row,"rewrite",base,Date.parse(requested))).ok);
  assert.equal(await pendingRewrites(db),1);
  const claimed=await claimBolOrders(db,ticket,"rewrite");
  assert.equal(claimed.length,1);assert.equal(claimed[0].ticket_id,ticket);
  assert.equal(await pendingRewrites(db),0);
  await settleBolOrders(db,ticket,[id],async()=>row);
  assert.equal((await readBolOrders(db))[0].state,"incident");
  assert.ok((await queueBolOrder(db,row,"defer",base,Date.parse(requested))).ok);
  assert.equal((await claimBolOrders(db,ticket,"rewrite")).length,0);
  assert.equal((await claimBolOrders(db,ticket,"hourly")).length,1);
  await settleBolOrders(db,ticket,[],async()=>{throw Error("no evidence lookup without updated ID");});
  assert.equal((await readBolOrders(db))[0].state,"queued");
  assert.equal(bolOrderProjection([row],await readBolOrders(db)).length,0);
  await claimBolOrders(db,ticket,"hourly");
  await settleBolOrders(db,ticket,[id],async()=>({...row,verified_at:updated}));
  assert.equal((await readBolOrders(db)).length,0);
  assert.equal(bolOrderProjection([row],await readBolOrders(db)).length,1);
 }finally{sql.close();}
});
