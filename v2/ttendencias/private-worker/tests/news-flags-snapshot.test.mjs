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
test("D1 news snapshot uses one indexed row per hit and patches atomically across writers",async()=>{
 const {sql,db,trace}=fixture();
 const t=1000000000;
 const a="ttn2-"+"a".repeat(24), b="ttn2-"+"b".repeat(24);
 sql.prepare("INSERT INTO news_master_flags(event_id,marked_red) VALUES(?,1)").run(a);
 assert.equal((await readNewsFlags(db,()=>t))[0].marked_red,1);
 trace.length=0;
 for(let i=0;i<100;i++)assert.equal((await readNewsFlags(db,()=>t+1))[0].event_id,a);
 assert.equal(trace.length,100);
 assert.ok(trace.every(q=>q.startsWith("SELECT payload FROM news_master_flags_snapshot_v2")));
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
 assert.ok(trace.some(q=>q.startsWith("INSERT INTO news_master_flags_snapshot_v2")));
});
test("154 red changes update one snapshot without full history rebuilds",async()=>{
 const {sql,db,trace}=fixture();
 const t=1000000000;
 const ids=Array.from({length:553},(_,i)=>"ttn2-"+String(i).padStart(24,"0"));
 const insert=sql.prepare("INSERT INTO news_master_flags(event_id,marked_red) VALUES(?,0)");
 for(const id of ids)insert.run(id);
 await readNewsFlags(db,()=>t);
 trace.length=0;
 const mark=sql.prepare("UPDATE news_master_flags SET marked_red=1 WHERE event_id=?");
 for(const [i,id] of ids.slice(0,154).entries()){
  mark.run(id);
  const rows=await readNewsFlags(db,()=>t+i+1);
  assert.equal(rows.length,553);
  assert.equal(rows.filter(row=>row.marked_red===1).length,i+1);
 }
 assert.equal(trace.length,154);
 assert.ok(trace.every(q=>q.startsWith("SELECT payload FROM news_master_flags_snapshot_v2")));
 assert.equal(sql.prepare("SELECT cached_at_ms FROM news_master_flags_snapshot_v2").get().cached_at_ms,t);
 assert.deepEqual((await readNewsFlags(db,()=>t+200)).sort((a,b)=>a.event_id.localeCompare(b.event_id)),
  sql.prepare("SELECT event_id,suppressed_at,published_at,marked_red FROM news_master_flags ORDER BY event_id").all().map(row=>({...row})));
});

test("incremental snapshot handles arbitrary keys, identity changes, rollback, and unchanged writes",async()=>{
 const {sql,db,trace}=fixture(),t=1000000000;
 const a='key."odd"[0]', b="otra ñ", c="renamed";
 const empty="";
 sql.prepare("INSERT INTO news_master_flags(event_id,marked_red) VALUES(?,1)").run(a);
 await readNewsFlags(db,()=>t);
 sql.prepare("INSERT INTO news_master_flags(event_id,published_at,marked_red) VALUES(?,?,1)").run(b,"2026-11-28T07:00:00Z");
 sql.prepare("INSERT INTO news_master_flags(event_id,marked_red) VALUES(?,1)").run(empty);
 assert.ok((await readNewsFlags(db,()=>t+1)).some(x=>x.event_id===empty));
 sql.prepare("DELETE FROM news_master_flags WHERE event_id=?").run(empty);
 sql.prepare("UPDATE news_master_flags SET event_id=?,marked_red=0 WHERE event_id=?").run(c,a);
 let rows=await readNewsFlags(db,()=>t+1);
 assert.deepEqual(rows.map(x=>x.event_id).sort(),[b,c].sort());
 assert.equal(rows.find(x=>x.event_id===c).marked_red,0);
 const snapshot=()=>sql.prepare("SELECT payload,cached_at_ms FROM news_master_flags_snapshot_v2").get();
 const before=snapshot();
 sql.prepare("UPDATE news_master_flags SET marked_red=0 WHERE event_id=?").run(c);
 assert.deepEqual(snapshot(),before);
 sql.exec("BEGIN");
 sql.prepare("DELETE FROM news_master_flags WHERE event_id=?").run(b);
 sql.exec("ROLLBACK");
 assert.deepEqual(snapshot(),before);
 sql.prepare("DELETE FROM news_master_flags WHERE event_id=?").run(b);
 trace.length=0;
 assert.deepEqual((await readNewsFlags(db,()=>t+2)).map(x=>x.event_id),[c]);
 assert.equal(trace.length,1);
});

test("bad snapshot is invalidated without blocking authoritative R action",async()=>{
 const {sql,db,trace}=fixture(),t=1000000000,id="ttn2-"+"a".repeat(24);
 sql.prepare("INSERT INTO news_master_flags(event_id,marked_red) VALUES(?,0)").run(id);
 await readNewsFlags(db,()=>t);
 sql.prepare("UPDATE news_master_flags_snapshot_v2 SET payload=? WHERE id=1").run("bad json");
 sql.prepare("UPDATE news_master_flags SET marked_red=1 WHERE event_id=?").run(id);
 assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM news_master_flags_snapshot_v2").get().n,0);
 trace.length=0;
 assert.equal((await readNewsFlags(db,()=>t+1))[0].marked_red,1);
 assert.ok(trace.some(q=>q.startsWith("INSERT INTO news_master_flags_snapshot_v2")));
 sql.prepare("UPDATE news_master_flags_snapshot_v2 SET payload=? WHERE id=1").run(JSON.stringify({oversized:"x".repeat(1500001)}));
 sql.prepare("UPDATE news_master_flags SET marked_red=0 WHERE event_id=?").run(id);
 assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM news_master_flags_snapshot_v2").get().n,0);
 assert.equal((await readNewsFlags(db,()=>t+2))[0].marked_red,0);
});

test("existing v1 invalidation triggers remain intact for rollback",async()=>{
 const {sql,db}=fixture(),t=1000000000,id="ttn2-"+"a".repeat(24);
 sql.exec("CREATE TABLE news_master_flags_snapshot_v1(id INTEGER PRIMARY KEY,payload TEXT NOT NULL,cached_at_ms INTEGER NOT NULL); CREATE TRIGGER news_master_flags_snapshot_v1_update AFTER UPDATE ON news_master_flags BEGIN DELETE FROM news_master_flags_snapshot_v1 WHERE id=1; END");
 sql.prepare("INSERT INTO news_master_flags(event_id,marked_red) VALUES(?,0)").run(id);
 sql.prepare("INSERT INTO news_master_flags_snapshot_v1 VALUES(1,'[]',?)").run(t);
 await readNewsFlags(db,()=>t);
 sql.prepare("UPDATE news_master_flags SET marked_red=1 WHERE event_id=?").run(id);
 assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM news_master_flags_snapshot_v1").get().n,0);
 assert.equal((await readNewsFlags(db,()=>t+1))[0].marked_red,1);
});

test("missing snapshot support falls back to authoritative rows rather than hiding or resurrecting news",async()=>{
 const {sql,db}=fixture();
 sql.prepare("INSERT INTO news_master_flags(event_id,suppressed_at) VALUES(?,?)").run("ttn2-"+"c".repeat(24),"2026-11-26T20:00:00Z");
 const failure={prepare:db.prepare,async batch(){throw Error("DDL unavailable");}};
 assert.equal((await readNewsFlags(failure))[0].suppressed_at,"2026-11-26T20:00:00Z");
});
