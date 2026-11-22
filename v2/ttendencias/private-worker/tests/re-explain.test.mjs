import test from "node:test";
import assert from "node:assert/strict";
import worker from "../src/index.js";

const origin="https://v2-private.example.workers.dev";
const id="trv2-1234567890abcdef12345678", stamp="2026-11-15T13:02:00Z";
const pass="An-example-long-unique-password-12345";
const env={AUTH_PASSWORD:pass,SESSION_SECRET:"an-example-super-secret-longer-than-32-chars-for-tests-only",SESSION_HOURS:"720",ASSETS:{fetch:async()=>new Response("ok")}};
let item={trend_id:id,revision:1,entered_top30_at:stamp,status:"explicada",re_in_progress:false};
globalThis.fetch=async()=>new Response(JSON.stringify({project:"ttactualidad-v2",count:1,items:[item]}));
function fakeDB(){
 const saved=[],contexts=[],marks=new Map(),state={rejectEnqueue:false};
 return {saved,contexts,marks,state,
 async batch(statements){
  // Simulate D1's atomic batch: an unsuccessful enqueue must not erase R.
  const previous=saved.map(row=>row.slice()),priorMarks=new Map(marks);
  try{
   const results=[];
   for(const statement of statements)results.push(await statement.run());
   return results;
  }
  catch(error){
   saved.splice(0,saved.length,...previous);marks.clear();
   for(const [key,value] of priorMarks)marks.set(key,value);
   throw error;
  }
 },
 prepare(sql){let params=[];return {
  bind(...args){params=args;return this;},
  async all(){assert.match(sql,/SELECT trend_id, base_revision/);return {results:saved.map(x=>({trend_id:x[0],base_revision:x[1],status:"requested"}))};},
  async run(){
   if(sql.includes("UPDATE red_marks_snapshot"))return {success:true};
   if(sql.includes("DELETE FROM red_marks")){marks.delete(params[0]);return {success:true};}
   if(sql.includes("CREATE TABLE IF NOT EXISTS re_x_context"))return {success:true};
   if(sql.includes("INSERT INTO re_x_context")){contexts.push({trend_id:params[0],base_revision:params[1],hints:params[2]});return {success:true};}
   assert.match(sql,/INSERT INTO re_requests/);
   if(state.rejectEnqueue)throw Error("SIMULATED_D1_ERROR");
   if(!saved.some(x=>x[0]===params[0]&&x[1]===params[1]))saved.push(params);
   return {success:true};
  }
 };}};
}
async function login(){
 const r=await worker.fetch(new Request(origin+"/api/login",{method:"POST",headers:{origin,"x-ttv2-action":"1","content-type":"application/json"},body:JSON.stringify({password:pass})}),env);
 assert.equal(r.status,200);return r.headers.get("set-cookie").split(";")[0];
}
function req(cookie,body,headers={}){
 return new Request(origin+"/api/re-explain",{method:body?"POST":"GET",headers:{cookie,...(body?{origin,"x-ttv2-action":"1","content-type":"application/json"}:{}),...headers},...(body?{body:JSON.stringify(body)}:{})});
}
const payload={trend_id:id,revision:1,entered_top30_at:stamp};
test("RE requires signed session and same-origin POST",async()=>{
 const db=fakeDB(),bound={...env,MARKS_DB:db};
 assert.equal((await worker.fetch(req("",payload),bound)).status,401);
 const cookie=await login();
 assert.equal((await worker.fetch(req(cookie,payload,{origin:"https://evil.example"}),bound)).status,405);
 assert.equal(db.saved.length,0);
});
test("RE queues exactly one request, and rejects obsolete revision",async()=>{
 const db=fakeDB(),bound={...env,MARKS_DB:db},cookie=await login();
 const unrelated="trv2-aaaaaaaaaaaaaaaaaaaaaaaa";
 db.marks.set(id,stamp);db.marks.set(unrelated,stamp);
 const reset=await worker.fetch(req(cookie,payload),bound);
 assert.equal(reset.status,202);
 assert.equal((await reset.json()).marked_red,false,"REI-T confirms red mark removal");
 assert.equal(db.marks.has(id),false,"REI-T removes its own R on D1");
 assert.equal(db.marks.get(unrelated),stamp,"all other red marks stay unchanged");
 assert.equal((await worker.fetch(req(cookie,payload),bound)).status,202);
 assert.equal(db.saved.length,1);
 const rows=await (await worker.fetch(req(cookie),bound)).json();
 assert.equal(rows.requests[0].trend_id,id);
 assert.equal((await worker.fetch(req(cookie,{...payload,revision:4}),bound)).status,409);
 item={...item,re_in_progress:true};
  // RE is a user-authorized reset even during an earlier re-explanation.
  assert.equal((await worker.fetch(req(cookie,payload),bound)).status,202);
  assert.equal((await worker.fetch(req(cookie,{...payload,mode:"x",hints:"Contrasta en X el origen y la fecha de esta tendencia."}),bound)).status,409);
});

test("RE and RE-X accept pending and in-progress trends without changing an active chat",async()=>{
 const db=fakeDB(),bound={...env,MARKS_DB:db},cookie=await login();
 db.marks.set(id,stamp);
 item={...item,status:"pendiente",re_in_progress:false};
 assert.equal((await worker.fetch(req(cookie,{...payload,mode:"x",hints:"Investiga este término en X y contrasta la fecha de hoy."}),bound)).status,202);
 assert.equal(db.marks.get(id),stamp,"RE-X does not remove R");
 item={...item,status:"en_elaboracion",revision:2};
 const active={...payload,revision:2,mode:"x",hints:"Comprueba los mensajes del hilo de hoy en X y su fuente original."};
 assert.equal((await worker.fetch(req(cookie,active),bound)).status,202);
 assert.equal(db.saved.length,2);
 assert.equal(db.contexts.length,2);
 assert.equal(db.contexts[0].hints,"Investiga este término en X y contrasta la fecha de hoy.");
 assert.equal(db.contexts[1].hints,active.hints);
 assert.equal((await worker.fetch(req(cookie,{...active,revision:3}),bound)).status,409);
});

test("RE accepts an interrupted incident for an immediate reset",async()=>{
  const db=fakeDB(),bound={...env,MARKS_DB:db},cookie=await login();
  db.marks.set(id,stamp);
  item={...item,status:"incidencia",editorial_status:"in_progress",revision:5,re_in_progress:false};
  const reset={...payload,revision:5};
  assert.equal((await worker.fetch(req(cookie,reset),bound)).status,202);
  assert.equal(db.marks.has(id),false,"incident REI-T also removes R");
  assert.equal(db.saved.length,1);
  const requests=await(await worker.fetch(req(cookie),bound)).json();
  assert.equal(requests.requests[0].base_revision,5);
});

test("failed REI-T leaves the red mark and the editorial queue unchanged",async()=>{
 const db=fakeDB(),bound={...env,MARKS_DB:db},cookie=await login();
 db.marks.set(id,stamp);db.state.rejectEnqueue=true;
 item={...item,status:"explicada",revision:1,re_in_progress:false};
 assert.equal((await worker.fetch(req(cookie,payload),bound)).status,503);
 assert.equal(db.marks.get(id),stamp);
 assert.equal(db.saved.length,0);
});
