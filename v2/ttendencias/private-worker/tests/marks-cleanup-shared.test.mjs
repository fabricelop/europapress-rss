import test from "node:test";
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {expireTrendMarksOnce} from "../src/index.js";
function fixture(){
 const sql=new DatabaseSync(":memory:");sql.exec("CREATE TABLE red_marks(trend_id TEXT PRIMARY KEY,entered_top30_at TEXT NOT NULL)");
 let scans=0;
 function adapter(){
  const prep=(query,args=[])=>({query,args,bind(...a){return prep(query,a)},async first(){return sql.prepare(query).get(...args)||null;}});
  return {prepare:prep,async batch(stmts){
   sql.exec("BEGIN");try{
    const out=stmts.map(s=>{if(s.query.startsWith("DELETE FROM red_marks"))scans++;const r=sql.prepare(s.query).run(...s.args);return {success:true,meta:{changes:Number(r.changes)}};});
    sql.exec("COMMIT");return out;
   }catch(e){sql.exec("ROLLBACK");throw e;}
  }};
 }
 return {sql,adapter,scans:()=>scans};
}
const id=n=>"trv2-"+String(n).padStart(24,"0");
const now=Date.now()-60000, stamp=n=>new Date(n).toISOString();
const view=(capture=now)=>({captured_at:stamp(capture),items:Array.from({length:30},(_,i)=>({rank:i+1,trend_id:id(i+1),entered_top30_at:stamp(now-120000)}))});
test("shared cleanup across fresh Worker bindings executes deletion once per capture, preserves newer marks",async()=>{
 const {sql,adapter,scans}=fixture();
 sql.prepare("INSERT INTO red_marks VALUES(?,?)").run(id(99),stamp(now-1000));
 sql.prepare("INSERT INTO red_marks VALUES(?,?)").run(id(1),stamp(now-1000));
 sql.prepare("INSERT INTO red_marks VALUES(?,?)").run(id(98),stamp(now+20000));
 assert.equal(await expireTrendMarksOnce(adapter(),view()),true);
 assert.equal(scans(),1);
 assert.deepEqual(sql.prepare("SELECT trend_id FROM red_marks ORDER BY trend_id").all().map(x=>x.trend_id),[id(1),id(98)]);
 for(let i=0;i<100;i++)assert.equal(await expireTrendMarksOnce(adapter(),view()),false);
 assert.equal(scans(),1);
 assert.equal(await expireTrendMarksOnce(adapter(),view(now-10000)),false);
 assert.equal(await expireTrendMarksOnce(adapter(),{...view(now+10000),items:view().items.slice(0,29)}),false);
 assert.equal(scans(),1);
 assert.equal(await expireTrendMarksOnce(adapter(),view(now+30000)),true);
 assert.equal(scans(),2);
 assert.deepEqual(sql.prepare("SELECT trend_id FROM red_marks").all().map(x=>x.trend_id),[id(1)]);
});
test("cleanup failure rolls back marks and stamp",async()=>{
 const {sql,adapter}=fixture();
 await expireTrendMarksOnce(adapter(),view());
 sql.prepare("INSERT INTO red_marks VALUES(?,?)").run(id(99),stamp(now+1));
 sql.exec("CREATE TRIGGER reject_cleanup BEFORE UPDATE ON red_marks_cleanup_v1 BEGIN SELECT RAISE(ABORT,'test failure'); END");
 await assert.rejects(expireTrendMarksOnce(adapter(),view(now+10000)));
 assert.equal(sql.prepare("SELECT trend_id FROM red_marks").get().trend_id,id(99));
 assert.equal(sql.prepare("SELECT captured_ms FROM red_marks_cleanup_v1").get().captured_ms,now);
});
