import test from "node:test";
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {READ_BUDGET_INDEXES,ensureReadBudgetIndexes} from "../src/d1-read-indexes.js";

const schemas=[
 "CREATE TABLE re_requests(trend_id TEXT,base_revision INTEGER,status TEXT,requested_at TEXT)",
 "CREATE TABLE image_suppressions(trend_id TEXT,revision INTEGER,suppressed_at TEXT)",
 "CREATE TABLE public_image_prefs(trend_id TEXT,revision INTEGER,visible INTEGER,updated_at TEXT)",
 "CREATE TABLE incident_rex_requests(trend_id TEXT,base_revision INTEGER,hints TEXT,requested_at TEXT)",
 "CREATE TABLE incident_retry_requests(trend_id TEXT,base_revision INTEGER,instructions TEXT,requested_at TEXT)",
 "CREATE TABLE trend_image_retry_requests(trend_id TEXT,revision INTEGER,incident_at TEXT,editorial_sha256 TEXT,request_id TEXT,requested_at TEXT)",
 "CREATE TABLE publication_clicks(event_id TEXT,trend_id TEXT,revision INTEGER,trend_name TEXT,pressed_at_ms INTEGER)",
 "CREATE TABLE trend_topic_links(trend_id TEXT,revision INTEGER,origin_trend_id TEXT,origin_revision INTEGER,origin_name TEXT,invalidated_at_ms INTEGER)"
];
const queries=[
 "SELECT trend_id,base_revision,status FROM re_requests WHERE status IN ('requested','applied') ORDER BY requested_at DESC LIMIT 100",
 "SELECT trend_id,revision FROM image_suppressions ORDER BY suppressed_at DESC LIMIT 200",
 "SELECT trend_id,revision,visible FROM public_image_prefs ORDER BY updated_at DESC LIMIT 200",
 "SELECT trend_id,base_revision,hints FROM incident_rex_requests ORDER BY requested_at DESC LIMIT 200",
 "SELECT trend_id,base_revision,instructions FROM incident_retry_requests ORDER BY requested_at DESC LIMIT 200",
 "SELECT trend_id,revision,incident_at,editorial_sha256,request_id,requested_at FROM trend_image_retry_requests ORDER BY requested_at DESC LIMIT 200",
 "SELECT event_id,trend_id,revision,trend_name,pressed_at_ms FROM publication_clicks WHERE pressed_at_ms>0 AND pressed_at_ms<=100 ORDER BY pressed_at_ms ASC,event_id ASC LIMIT 500",
 "SELECT trend_id,revision,origin_trend_id,origin_revision,origin_name FROM trend_topic_links WHERE invalidated_at_ms IS NULL LIMIT 300"
];
test("real SQLite plans use added indexes; records and query results are preserved",async()=>{
 const sql=new DatabaseSync(":memory:");
 for(const schema of schemas)sql.exec(schema);
 for(let i=0;i<1000;i++){
   sql.prepare("INSERT INTO re_requests VALUES (?,?,?,?)").run("trend"+i,i,i%3===0?"requested":"archived",String(i).padStart(5,"0"));
   sql.prepare("INSERT INTO image_suppressions VALUES (?,?,?)").run("trend"+i,i,String(i).padStart(5,"0"));
   sql.prepare("INSERT INTO public_image_prefs VALUES (?,?,?,?)").run("trend"+i,i,i%2,String(i).padStart(5,"0"));
 }
 const before=queries.slice(0,3).map(q=>sql.prepare(q).all());
 let batches=0;
 const db={prepare(query){return {query,all:async()=>({results:sql.prepare(query).all()})};},
  async batch(statements){batches++;for(const stmt of statements)sql.exec(stmt.query);}};
 assert.equal((await ensureReadBudgetIndexes(db)).length,READ_BUDGET_INDEXES.length);
 for(let i=0;i<queries.length;i++){
   const plan=sql.prepare("EXPLAIN QUERY PLAN "+queries[i]).all().map(x=>x.detail).join(" ");
   assert.ok(plan.includes(READ_BUDGET_INDEXES[i][1]),plan);
   assert.doesNotMatch(plan,/TEMP B-TREE/);
 }
 for(let i=0;i<before.length;i++)assert.deepEqual(sql.prepare(queries[i]).all(),before[i]);
 assert.deepEqual(await ensureReadBudgetIndexes(db),[]);
 assert.equal(batches,1,"no recurring DDL after schema is ready");
 sql.close();
});
test("optional tables absent: create only the known table indexes and revisit later",async()=>{
 const calls=[];
 const db={prepare(query){return {query,all:async()=>({results:[{name:"re_requests"}]})};},async batch(stmts){calls.push(...stmts.map(x=>x.query));}};
 assert.deepEqual(await ensureReadBudgetIndexes(db),["idx_v2_re_active_recent"]);
 assert.equal(calls.length,1);
 assert.match(calls[0],/^CREATE INDEX IF NOT EXISTS/);
});
