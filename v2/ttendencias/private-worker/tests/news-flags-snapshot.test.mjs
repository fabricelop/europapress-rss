import test from "node:test";
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {readNewsFlags,projectMaster} from "../src/news-master.js";

function fixture(){
 const sql=new DatabaseSync(":memory:");
 sql.exec("CREATE TABLE news_master_flags(event_id TEXT PRIMARY KEY,suppressed_at TEXT,published_at TEXT,marked_red INTEGER NOT NULL DEFAULT 0)");
 const trace=[];
 const wrap=(query,args=[])=>({
  bind(...values){return wrap(query,values);},
  async first(){trace.push(query);return sql.prepare(query).get(...args)||null;},
  async all(){trace.push(query);return {results:sql.prepare(query).all(...args)};},
  query,args
 });
 const db={prepare:wrap,async batch(stmts){
  sql.exec("BEGIN");
  try{
   const result=stmts.map(s=>{
    trace.push(s.query);
    const st=sql.prepare(s.query);
    return /^SELECT /i.test(s.query)?{results:st.all(...s.args)}:(st.run(...s.args),{success:true});
   });
   sql.exec("COMMIT");return result;
  }catch(e){sql.exec("ROLLBACK");throw e;}
 }};
 return {sql,db,trace};
}
test("D1 news snapshot uses one indexed row per hit, no historical rescans, and invalidates atomically across writers",async()=>{
 const {sql,db,trace}=fixture();
 const t=1000000000;
 const a="ttn2-"+"a".repeat(24), b="ttn2-"+"b".repeat(24);
 sql.prepare("INSERT INTO news_master_flags(event_id,marked_red) VALUES(?,1)").run(a);
 assert.equal((await readNewsFlags(db,()=>t))[0].marked_red,1);
 trace.length=0;
 for(let i=0;i<100;i++)assert.equal((await readNewsFlags(db,()=>t+1))[0].event_id,a);
 assert.equal(trace.length,100);
 assert.ok(trace.every(q=>q.startsWith("SELECT payload FROM news_master_flags_snapshot_v1")));
 sql.prepare("UPDATE news_master_flags SET suppressed_at=? WHERE event_id=?").run("2026-11-26T20:00:00Z",a);
 let rows=await readNewsFlags(db,()=>t+2);
 assert.equal(rows[0].suppressed_at,"2026-11-26T20:00:00Z");
 const master={items:[{id:a,title:"A",verified_at:"2026-11-26T20:00:00Z",sources:[]},{id:b,title:"B",verified_at:"2026-11-26T19:00:00Z",sources:[]}]};
 assert.deepEqual(projectMaster(master,rows).items.map(x=>x.id),[b]);
 sql.prepare("INSERT INTO news_master_flags(event_id,published_at,marked_red) VALUES(?,?,1)").run(b,"2026-11-26T21:00:00Z");
 rows=await readNewsFlags(db,()=>t+3);
 assert.equal(rows.find(x=>x.event_id===b).published_at,"2026-11-26T21:00:00Z");
 sql.prepare("DELETE FROM news_master_flags WHERE event_id=?").run(a);
 rows=await readNewsFlags(db,()=>t+4);
 assert.deepEqual(rows.map(x=>x.event_id),[b]);
 trace.length=0;
 await readNewsFlags(db,()=>t+900005);
 assert.ok(trace.some(q=>q.startsWith("INSERT INTO news_master_flags_snapshot_v1")));
});
test("missing snapshot support falls back to authoritative rows rather than hiding or resurrecting news",async()=>{
 const {sql,db}=fixture();
 sql.prepare("INSERT INTO news_master_flags(event_id,suppressed_at) VALUES(?,?)").run("ttn2-"+"c".repeat(24),"2026-11-26T20:00:00Z");
 const failure={prepare:db.prepare,async batch(){throw Error("DDL unavailable");}};
 assert.equal((await readNewsFlags(failure))[0].suppressed_at,"2026-11-26T20:00:00Z");
});
