import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {validSelection,selectionMatches,freezeSelection,userBulletin,machineBulletin,automaticSelection,decodeTicket,validatedRunReport} from "../src/trend-manual-bulletin.js";

const one={trend_id:"trv2-"+"a".repeat(24),revision:2};
const two={trend_id:"trv2-"+"b".repeat(24),revision:1};
const statusJson=(body,status=200)=>({status,body});
const top={items:[{...one,name:"Madrid",rank:1},{...two,name:"Betis",rank:2}]};
const envForTest=()=>({MARKS_DB:db(),SESSION_SECRET:"bol-test-session-secret-"+"s".repeat(40)});

function db(){
 let row=null;
 return {prepare(sql){let values=[];const query={
  bind(...args){values=args;return query;},
  async run(){assert.match(sql,/CREATE TABLE/);return {success:true};},
  async first(){
   if(sql.startsWith("SELECT"))return row;
   if(sql.startsWith("INSERT")){
    if(row&&(row.state==="QUEUED"||row.state==="RUNNING"||row.requested_ms>=values[3]))return null;
    row={request_id:values[0],selected:values[1],requested_ms:values[2],state:"QUEUED",started_ms:null,finished_ms:null,result:null,created:null};
    return row;
   }
   if(sql.includes("SET state=?")){
    if(!row||row.request_id!==values[4]||row.state!=="RUNNING")return null;
    row={...row,state:values[0],finished_ms:values[1],result:values[2],created:values[3]};return row;
   }
   if(sql.includes("SET state='INCIDENT'")){
    if(!row||row.request_id!==values[1]||row.state!=="RUNNING"||row.started_ms>=values[2])return null;
    row={...row,state:"INCIDENT",finished_ms:values[0],result:"WATCHER_TIMEOUT",created:0};return row;
   }
   if(sql.includes("SET state='RUNNING'")){
    if(!row||row.request_id!==values[1]||row.state!=="QUEUED")return null;
    row={...row,state:"RUNNING",started_ms:values[0]};return row;
   }
   throw Error("Unexpected SQL " + sql);
  }
 };return query;}};
}
const json=(data,status=200)=>statusJson(data,status);
const fetcher=async url=>url.includes("api.github.com/user")?
 {ok:true,json:async()=>({id:7257052,login:"fabricelop"})}:
 {ok:true,text:async()=>JSON.stringify(top)};
const request=(method,body,token=false)=>new Request("https://ttactualidad-v2-private-test.fabricelop.workers.dev/api/trend-bulletin",{
 method,headers:{"origin":"https://ttactualidad-v2-private-test.fabricelop.workers.dev","x-ttv2-action":"1",
  ...(token?{authorization:"Bearer "+"t".repeat(35)}:{})},
 ...((method==="POST"&&body!==undefined)?{body:JSON.stringify(body)}:{})});

test("BOL accepts only 1-30 unique typed revisions in current Top30",()=>{
 assert.equal(validSelection([one,two]),true);
 const chosen26=Array.from({length:26},(_,i)=>({trend_id:"trv2-"+i.toString(16).padStart(24,"0"),revision:1}));
 assert.equal(validSelection(chosen26),true);
 assert.ok(JSON.stringify({selected:chosen26}).length<4000);
 assert.equal(validSelection([]),false);
 assert.equal(validSelection([one,one]),false);
 assert.equal(validSelection([{...one,revision:"2"}]),false);
 assert.equal(validSelection([{...one,title:"untrusted"}]),false);
 assert.equal(validSelection([{...one,snapshot:{name:"Ataque inyectado"}}]),false);
 assert.equal(selectionMatches([one],top),true);
 assert.equal(selectionMatches([{...one,revision:1}],top),false);
 assert.equal(selectionMatches([one],{items:[...top.items,top.items[0]]}),false);
});

test("BOL is a manual dialog in both V2 tabs; page load cannot enqueue news",()=>{
 const html=readFileSync(new URL("../web-source/index.html",import.meta.url),"utf8");
 const js=readFileSync(new URL("../web-source/bol.js",import.meta.url),"utf8");
 const build=readFileSync(new URL("../scripts/build.mjs",import.meta.url),"utf8");
 assert.match(html,/src="\.\/bol\.js\?v=3"/);
 assert.match(build,/"bol\.js"/);
 assert.match(js,/"BOL"/);
 assert.match(js,/showModal\(\)/);
 assert.match(js,/"\/api\/trend-bulletin"/);
 assert.doesNotMatch(js,/if\(!confirm\(/);
 assert.match(js,/dialog\.close\(\)/);
 assert.match(js,/BOL recibido:/);
 assert.match(js,/bol-inline-error/);
 assert.match(js,/snapshot_signature/);
 assert.doesNotMatch(js,/fetch\("\/api\/state\/web-top30\.json"/);
 assert.match(js,/bulletin_already_requested/);
 assert.match(js,/bol-receipt/);
 const css=readFileSync(new URL("../web-source/styles.css",import.meta.url),"utf8");
 assert.match(css,/\.bol-receipt\{position:fixed/);
 assert.doesNotMatch(js,/setInterval\s*\(/);
});

test("only a same-origin BOL click queues a request; duplicate clicks cannot duplicate jobs",async()=>{
 const env=envForTest(),clock=()=>1000000;
 const opts={json,sameOrigin:()=>true,fetcher,clock};
 const initial=await userBulletin(request("GET"),env,opts);
 assert.equal(initial.body.state,"IDLE");
 const posted=await userBulletin(request("POST",{selected:[one]}),env,opts);
 assert.equal(posted.status,202);assert.equal(posted.body.selected_count,1);
 assert.equal((await userBulletin(request("POST",{selected:[one]}),env,opts)).status,409);
 assert.equal((await userBulletin(request("POST",{selected:[{...one,revision:9}]}),env,opts)).body.error,"selection_outdated");
 const forbidden=await userBulletin(request("POST",{selected:[one]}),env,{...opts,sameOrigin:()=>false});
 assert.equal(forbidden.status,403);
});

test("machine can claim and close only the exact pending owner request",async()=>{
 const env=envForTest(),opts={json,fetcher,clock:()=>1000000};
 const queued=await userBulletin(request("POST",{selected:[one,two]}),env,{...opts,sameOrigin:()=>true});
 const bad=await machineBulletin(request("GET"),env,opts);assert.equal(bad.status,401);
 const ticket=await machineBulletin(request("GET",undefined,true),env,opts);
 assert.equal(ticket.body.state,"QUEUED");
 assert.deepEqual(ticket.body.selected.map(({trend_id,revision})=>({trend_id,revision})),[one,two]);
 assert.deepEqual(ticket.body.selected[0].snapshot,
  {rank:1,name:"Madrid",captured_at:null,explanation:""});
 const claim=await machineBulletin(request("POST",{action:"start",request_id:queued.body.request_id},true),env,opts);
 assert.equal(claim.body.state,"RUNNING");
 const duplicate=await machineBulletin(request("POST",{action:"start",request_id:queued.body.request_id},true),env,opts);
 assert.equal(duplicate.status,409);
 const finished=await machineBulletin(request("POST",{action:"finish",request_id:queued.body.request_id,result:"NO_NEWS",created:0},true),env,opts);
 assert.equal(finished.body.state,"NO_NEWS");
 assert.equal((await machineBulletin(request("POST",{action:"finish",request_id:queued.body.request_id,result:"NO_NEWS",created:0},true),env,opts)).status,409);
});

test("BOL freezes selected GitHub hints at click; later Top30 changes do not erase them",async()=>{
 const currentTop={items:[{...one,name:"Madrid",rank:1,status:"explicada",
  captured_at:"2026-11-22T17:50:00Z",explanation:"Dato inicial"}]};
 const dynamicFetch=async url=>url.includes("api.github.com/user")?
  {ok:true,json:async()=>({id:7257052,login:"fabricelop"})}:
  {ok:true,text:async()=>JSON.stringify(currentTop)};
 const env=envForTest(),opts={json,fetcher:dynamicFetch,clock:()=>1000000};
 const accepted=await userBulletin(request("POST",{selected:[one]}),env,{...opts,sameOrigin:()=>true});
 assert.equal(accepted.status,202);
 currentTop.items=[{...two,name:"Nueva tendencia",rank:1}];
 const ticket=await machineBulletin(request("GET",undefined,true),env,opts);
 assert.equal(ticket.body.state,"QUEUED");
 assert.deepEqual(ticket.body.selected,[{...one,snapshot:{rank:1,name:"Madrid",
  captured_at:"2026-11-22T17:50:00Z",explanation:"Dato inicial"}}]);
 assert.equal(freezeSelection([one],{items:[{...one,name:"Madrid",rank:1}]}).length,1);
});

test("BOL accepts signed selections even after selected trend leaves Top30 or revision changes",async()=>{
 const original={items:[{...one,name:"Madrid",rank:1,status:"explicada",explanation:"Antes de salir",
    captured_at:"2026-11-22T17:50:00Z"},{...two,name:"Betis",rank:2,status:"pendiente"}]};
 let visible=original,githubReads=0;
 const changedFetcher=async url=>{
  if(url.includes("api.github.com/user"))return {ok:true,json:async()=>({id:7257052,login:"fabricelop"})};
  githubReads++;
  return {ok:true,text:async()=>JSON.stringify(visible)};
 };
 const env=envForTest(),opts={json,sameOrigin:()=>true,fetcher:changedFetcher,clock:()=>1000000};
 const opened=await userBulletin(request("GET"),env,opts);
 assert.equal(opened.status,200);
 assert.equal(opened.body.snapshot.items.length,2);
 assert.match(opened.body.snapshot_signature,/^[a-f0-9]{64}$/);
 // Both IDs vanish or change after the dialog opens. A current-Top30
 // comparison must never silently discard the original owner selection.
 visible={items:[{...two,revision:9,name:"Otra revisión",rank:1}]};
 const accepted=await userBulletin(request("POST",{selected:[one,two],
   snapshot:opened.body.snapshot,snapshot_signature:opened.body.snapshot_signature}),env,opts);
 assert.equal(accepted.status,202);
 assert.equal(accepted.body.selected_count,2);
 assert.equal(githubReads,1,"the signed POST must not re-fetch Github or Cloudflare");
 const ticket=await machineBulletin(request("GET",undefined,true),env,opts);
 assert.deepEqual(ticket.body.selected,[
  {...one,snapshot:{rank:1,name:"Madrid",captured_at:"2026-11-22T17:50:00Z",explanation:"Antes de salir"}},
  {...two,snapshot:{rank:2,name:"Betis",captured_at:null,explanation:""}}
 ]);
});

test("signed BOL snapshot cannot be forged, altered, reused after expiry or expanded",async()=>{
 const env=envForTest(),opts={json,sameOrigin:()=>true,fetcher,clock:()=>1000000};
 const opened=(await userBulletin(request("GET"),env,opts)).body;
 const base={selected:[one],snapshot:opened.snapshot,snapshot_signature:opened.snapshot_signature};
 assert.equal((await userBulletin(request("POST",{...base,
  snapshot:{...base.snapshot,items:[{...base.snapshot.items[0],name:"Inventado"},...base.snapshot.items.slice(1)]}}),env,opts)).body.error,
  "snapshot_invalid");
 assert.equal((await userBulletin(request("POST",{...base,snapshot_signature:"0".repeat(64)}),env,opts)).body.error,
  "snapshot_invalid");
 assert.equal((await userBulletin(request("POST",{...base,selected:[{...one,revision:22}]}),env,opts)).body.error,
  "selection_outdated");
 assert.equal((await userBulletin(request("POST",base),env,{...opts,clock:()=>1000000+3600001})).body.error,
  "snapshot_expired");
 // An obsolete mobile tab without a snapshot still follows the original
 // strict path, so it cannot turn an old ID into an unverified request.
 assert.equal((await userBulletin(request("POST",{selected:[{...one,revision:22}]}),env,opts)).body.error,
  "selection_outdated");
});

test("all 30 explained trends fit the bounded signed selection without another source read",async()=>{
 const items=Array.from({length:30},(_,i)=>({
  trend_id:"trv2-"+i.toString(16).padStart(24,"0"),revision:1,rank:i+1,
  name:"Tema "+i,status:"explicada",explanation:"Contexto verificado previamente. "+"x".repeat(1450)}));
 let reads=0;
 const source=async()=>{reads++;return {ok:true,text:async()=>JSON.stringify({items})};};
 const env=envForTest(),opts={json,sameOrigin:()=>true,fetcher:source,clock:()=>2000000};
 const opened=await userBulletin(request("GET"),env,opts);
 assert.equal(opened.status,200);
 const selected=items.map(({trend_id,revision})=>({trend_id,revision}));
 const body={selected,snapshot:opened.body.snapshot,snapshot_signature:opened.body.snapshot_signature};
 assert.ok(JSON.stringify(body).length<120000);
 const result=await userBulletin(request("POST",body),env,opts);
 assert.equal(result.status,202);
 assert.equal(result.body.selected_count,30);
 assert.equal(reads,1);
});

test("machine ownership verification has a bounded timeout and fails closed",async()=>{
 let checked=false;
 const authTimeout=async (url,options)=>{
  assert.match(url,/api\.github\.com\/user/);
  assert.ok(options.signal instanceof AbortSignal);
  checked=true;
  throw new Error("The operation has timed out");
 };
 const probe=request("GET",undefined,true);
 probe.headers.set("authorization","Bearer "+"u".repeat(35));
 const answer=await machineBulletin(probe,{MARKS_DB:db()},
  {json,fetcher:authTimeout,clock:()=>123});
 assert.equal(checked,true);
 assert.equal(answer.status,503);
 assert.equal(answer.body.error,"machine_auth_unavailable");
});

test("crashed BOL watcher is not retried or released until its 45m ceiling has passed",async()=>{
 const env=envForTest(),base={json,fetcher,clock:()=>1000000};
 const queued=await userBulletin(request("POST",{selected:[one]}),env,{...base,sameOrigin:()=>true});
 await machineBulletin(request("POST",{action:"start",request_id:queued.body.request_id},true),env,base);
 const early=await machineBulletin(request("POST",{action:"expire",request_id:queued.body.request_id},true),env,{...base,clock:()=>2000000});
 assert.equal(early.status,409);
 const late=await machineBulletin(request("POST",{action:"expire",request_id:queued.body.request_id},true),env,{...base,clock:()=>5000000});
 assert.equal(late.body.state,"INCIDENT");
});

test("automatic selection requires the same fresh complete Top30 and explained trends",()=>{
 const now=Date.parse("2026-11-25T18:00:00Z");
 const top={captured_at:new Date(now).toISOString(),items:Array.from({length:30},(_,i)=>({
  trend_id:"trv2-"+i.toString(16).padStart(24,"0"),revision:1,rank:i+1,name:"Tema "+i,
  status:i===0?"pendiente":"explicada",explanation:i===0?"":"Texto verificado"}))};
 assert.equal(automaticSelection(top,top.captured_at,now).length,29);
 assert.equal(automaticSelection(top,top.captured_at,now+21*60000),null);
 assert.equal(automaticSelection({...top,items:top.items.slice(0,29)},top.captured_at,now),null);
 assert.equal(automaticSelection(top,new Date(now-1000).toISOString(),now),null);
 assert.equal(decodeTicket(JSON.stringify([one])).mode,"manual");
});

test("automatic and manual requests share one SQLite slot, with durable replay fencing",{skip:Number(process.versions.node.split(".")[0])<22},async()=>{
 const {DatabaseSync}=await import("node:sqlite");
 const sqlite=new DatabaseSync(":memory:");
 const db={prepare(sql){
  let args=[];
  const q={bind(...a){args=a;return q;},async run(){return sqlite.prepare(sql).run(...args);},
   async first(){return sqlite.prepare(sql).get(...args)||null;},
   async all(){return {results:sqlite.prepare(sql).all(...args)};}};
  return q;
 },async batch(statements){
  sqlite.exec("BEGIN");
  try{for(const s of statements)await s.run();sqlite.exec("COMMIT");}
  catch(e){sqlite.exec("ROLLBACK");throw e;}
 }};
 try{
  // The original module caches table creation globally in this process.
  // Recreate the actual schema explicitly for this independent in-memory DB.
  sqlite.exec("CREATE TABLE trend_manual_bulletin(slot INTEGER PRIMARY KEY CHECK(slot=1),request_id TEXT NOT NULL,state TEXT NOT NULL,selected TEXT NOT NULL,requested_ms INTEGER NOT NULL,started_ms INTEGER,finished_ms INTEGER,result TEXT,created INTEGER)");
  let now=Date.parse("2026-11-25T18:00:00Z");
  let top;
  const fresh=()=>({captured_at:new Date(now).toISOString(),items:Array.from({length:30},(_,i)=>({
   trend_id:"trv2-"+i.toString(16).padStart(24,"0"),revision:1,rank:i+1,name:"Tema "+i,
   status:"explicada",explanation:"Texto verificado"}))});
  top=fresh();
  const env={MARKS_DB:db,SESSION_SECRET:"x".repeat(50),BOL_AUTO_ENABLED:"YES",BOL_EVOLUTION_ENABLED:"YES"};
  const opts={json,sameOrigin:()=>true,clock:()=>now,fetcher:async url=>url.includes("api.github.com/user")?
   {ok:true,json:async()=>({id:7257052,login:"fabricelop"})}:{ok:true,text:async()=>JSON.stringify(top)}};
  const autoId="12345678-1234-1234-1234-123456789abc";
  const cmd=()=>({action:"queue_auto",request_id:autoId,protocol:2,reason:"hourly",captured_at:top.captured_at});
  const disabled=await machineBulletin(request("POST",cmd(),true),{...env,BOL_AUTO_ENABLED:"NO"},opts);
  assert.equal(disabled.status,403);
  const auto=await machineBulletin(request("POST",cmd(),true),env,opts);
  assert.equal(auto.status,202);assert.equal(auto.body.request_id,autoId);
  const manual=await userBulletin(request("POST",{selected:[{trend_id:top.items[0].trend_id,revision:1}]}),env,opts);
  assert.equal(manual.status,409);
  const ticket=await machineBulletin(request("GET",undefined,true),env,opts);
  assert.equal(ticket.body.mode,"auto");
  assert.equal(ticket.body.selected.length,30);
  const old=await machineBulletin(request("POST",{action:"start",request_id:autoId},true),env,opts);
  assert.equal(old.status,403);
  const claim=await machineBulletin(request("POST",{action:"start",request_id:autoId,protocol:2},true),env,opts);
  assert.equal(claim.body.state,"RUNNING");
  const done=await machineBulletin(request("POST",{action:"finish",request_id:autoId,result:"NO_NEWS",created:0,protocol:2,updated_ids:[]},true),env,opts);
  assert.equal(done.body.state,"NO_NEWS");
  now+=180000;top=fresh();
  const later=await userBulletin(request("POST",{selected:[{trend_id:top.items[0].trend_id,revision:1}]}),env,opts);
  assert.equal(later.status,202);
  const repeat=await machineBulletin(request("POST",cmd(),true),env,opts);
  assert.equal(repeat.status,409);
  assert.equal(repeat.body.error,"auto_ticket_already_recorded");
  assert.equal((await machineBulletin(request("GET",undefined,true),env,opts)).body.request_id,later.body.request_id);
 }finally{sqlite.close();}
});

test("BOL report distinguishes article groups from a general failure and uses trusted trend names",()=>{
 const ticket={selected:[{...one,snapshot:{name:"Madrid"}}]};
 const group={code:"HOURLY_TWO_SOURCES_REQUIRED",scope:"article_group",trend_ids:[one.trend_id]};
 const report=validatedRunReport({result:"INCIDENT",created:1,updated_ids:[],incidents:[group]},ticket);
 assert.equal(report.created,1);
 assert.deepEqual(report.incidents[0].trend_names,["Madrid"]);
 assert.equal(report.general_incident,null);
 assert.equal(validatedRunReport({result:"INCIDENT",created:0,code:"BOL_RUN_FAILED"},ticket).general_incident,"BOL_RUN_FAILED");
 assert.equal(validatedRunReport({result:"PERSISTED",created:4,updated_ids:["ttn2-"+"a".repeat(24)]},ticket),null);
});
