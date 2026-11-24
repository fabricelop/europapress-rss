import test from "node:test";
import assert from "node:assert/strict";
import worker,{expireTrendMarks} from "../src/index.js";

const origin="https://v2-private.example.workers.dev";
const pass="An-example-long-unique-password-12345";
const env={
 AUTH_PASSWORD:pass,
 SESSION_SECRET:"an-example-super-secret-longer-than-32-chars-for-tests-only",
 SESSION_HOURS:"720",
 ASSETS:{fetch:async()=>new Response("ok")}
};
function fakeDB(){
 const db=new Map();
 const snapshot={row:null};
 const stats={fullScans:0};
 return {
  db,snapshot,stats,
  prepare(sql){
   let args=[];
   return {
    bind(...values){args=values;return this;},
    async first(){if(sql.includes("FROM red_marks_snapshot"))return snapshot.row;throw Error("Unexpected lookup: "+sql);},
    async all(){assert.match(sql,/SELECT trend_id/);stats.fullScans++;return {results:[...db.entries()].map(([trend_id,entered_top30_at])=>({trend_id,entered_top30_at}))};},
    async run(){
     if(sql.startsWith("CREATE TABLE IF NOT EXISTS red_marks_snapshot")){}
     else if(sql.startsWith("INSERT INTO red_marks_snapshot"))snapshot.row={payload:args[0],cached_at_ms:args[1]};
     else if(sql.startsWith("UPDATE red_marks_snapshot")&&snapshot.row)snapshot.row.cached_at_ms=0;
     else if(sql.startsWith("DELETE FROM red_marks WHERE julianday")){
      const [captured,payload]=args,active=JSON.parse(payload);let changes=0;
      for(const [id,marked] of db){
       if(Date.parse(marked)<=Date.parse(captured)&&(!active[id]||Date.parse(marked)<Date.parse(active[id]))){
        db.delete(id);changes++;
       }
      }
      return {success:true,meta:{changes}};
     }
     else if(sql.startsWith("DELETE FROM red_marks")) {const [id]=args;db.delete(id);}
     else if(sql.startsWith("INSERT INTO red_marks")){const [id,stamp]=args;db.set(id,stamp);}
     else throw Error("Unexpected SQL: "+sql);
     return {success:true};
    }
   }
  }
 };
}
const id="trv2-e94b2984c087ac403753b8c1", stamp="2026-11-14T00:00:00Z";
let top30=[{trend_id:id,entered_top30_at:stamp}];
globalThis.fetch=async()=>new Response(JSON.stringify({project:"ttactualidad-v2",count:top30.length,items:top30}),{status:200});
async function loggedIn(){
 const response=await worker.fetch(new Request(origin+"/api/login",{method:"POST",headers:{origin,"x-ttv2-action":"1","content-type":"application/json"},body:JSON.stringify({password:pass})}),env);
 assert.equal(response.status,200);
 return response.headers.get("set-cookie").split(";")[0];
}
function req(path,cookie,body){
 return new Request(origin+path,{
  method:body?"POST":"GET",
  headers:{"cookie":cookie,...(body?{origin,"x-ttv2-action":"1","content-type":"application/json"}:{})},
  ...(body?{body:JSON.stringify(body)}:{})
 });
}
test("R is shared for one Top30 stay; a complete exit or reentry expires it",async()=>{
 const storage=fakeDB(),bound={...env,MARKS_DB:storage};
 const a=await loggedIn(),b=await loggedIn();
 const original=Date.now()-12*60000;
 const oldEntry=new Date(original).toISOString();
 const markTime=new Date(original+60000).toISOString();
 const newEntry=new Date(original+5*60000).toISOString();
 const captured=new Date(original+6*60000).toISOString();
 const filler=Array.from({length:29},(_,i)=>({rank:i+2,trend_id:"trv2-"+String(i+1).padStart(24,"0"),entered_top30_at:oldEntry}));
 const complete=(first)=>({captured_at:captured,items:[{rank:1,...first},...filler]});
 const initial={trend_id:id,entered_top30_at:oldEntry};
 const returning={trend_id:id,entered_top30_at:newEntry};
 const replacement={trend_id:"trv2-eeeeeeeeeeeeeeeeeeeeeeee",entered_top30_at:newEntry};
 top30=[initial];
 const marked={...initial,marked:true};
 const response=await worker.fetch(req("/api/marks",a,marked),bound);
 assert.equal(response.status,200);
 const saved=await response.json();
 assert.ok(Date.parse(saved.marked_at)>=Date.parse(oldEntry));
 let res=await worker.fetch(req("/api/marks",b),bound);
 assert.equal((await res.json()).marks[id],saved.marked_at);
 res=await worker.fetch(req("/api/marks",b),bound);
 assert.equal((await res.json()).marks[id],saved.marked_at);
 assert.equal(storage.stats.fullScans,1,"polls reuse one D1 snapshot");
 // Model a mark made before these captured rankings and refresh its cache.
 storage.db.set(id,markTime);
 storage.db.set(filler[0].trend_id,markTime);
 storage.snapshot.row.cached_at_ms=0;
 assert.equal(await expireTrendMarks(storage,complete(initial)),true);
 assert.equal(storage.db.get(id),markTime,"a trend still present keeps R");
 assert.equal(await expireTrendMarks(storage,{...complete(replacement),items:filler}),false);
 assert.equal(storage.db.get(id),markTime,"incomplete capture never erases R");
 assert.equal(await expireTrendMarks(storage,complete(replacement)),true);
 assert.equal(storage.db.has(id),false,"confirmed exit deletes R");
 assert.equal(storage.db.get(filler[0].trend_id),markTime,"other active marks survive");
 top30=[returning];
 res=await worker.fetch(req("/api/marks",b),bound);
 assert.equal((await res.json()).marks[id],undefined,"reentry cannot restore R");
 assert.equal((await worker.fetch(req("/api/marks",a,marked),bound)).status,409,"old card cannot mark new stay");
 // If an exit was missed, the newer entry still expires the old R.
 storage.db.set(id,markTime);
 assert.equal(await expireTrendMarks(storage,complete(returning)),true);
 assert.equal(storage.db.has(id),false);
 const fresh=await worker.fetch(req("/api/marks",b,{...returning,marked:true}),bound);
 assert.equal(fresh.status,200);
 const freshStamp=(await fresh.json()).marked_at;
 assert.equal(storage.db.get(id),freshStamp);
 // Old observations cannot erase a more recent manual mark.
 assert.equal(await expireTrendMarks(storage,complete(replacement)),true);
 assert.equal(storage.db.get(id),freshStamp);
 assert.equal((await worker.fetch(req("/api/marks",a,{...returning,marked:false}),bound)).status,200);
 assert.equal(storage.db.has(id),false);
});
test("R rejects anonymous, cross-origin, and unbound storage; fail closed",async()=>{
 const cookie=await loggedIn();
 const storage=fakeDB(),bound={...env,MARKS_DB:storage};
 assert.equal((await worker.fetch(req("/api/marks",""),bound)).status,401);
 assert.equal((await worker.fetch(req("/api/marks",cookie),env)).status,503);
 const bad=req("/api/marks",cookie,{trend_id:id,entered_top30_at:stamp,marked:true});
 bad.headers.set("origin","https://foreign.example");
 assert.equal((await worker.fetch(bad,bound)).status,405);
});
