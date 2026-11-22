import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {validSelection,selectionMatches,freezeSelection,userBulletin,machineBulletin} from "../src/trend-manual-bulletin.js";

const one={trend_id:"trv2-"+"a".repeat(24),revision:2};
const two={trend_id:"trv2-"+"b".repeat(24),revision:1};
const statusJson=(body,status=200)=>({status,body});
const top={items:[{...one,name:"Madrid",rank:1},{...two,name:"Betis",rank:2}]};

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
 assert.match(html,/src="\.\/bol\.js\?v=2"/);
 assert.match(build,/"bol\.js"/);
 assert.match(js,/"BOL"/);
 assert.match(js,/showModal\(\)/);
 assert.match(js,/"\/api\/trend-bulletin"/);
 assert.doesNotMatch(js,/if\(!confirm\(/);
 assert.match(js,/dialog\.close\(\)/);
 assert.match(js,/BOL recibido:/);
 assert.match(js,/bol-inline-error/);
 assert.match(js,/current\.get\(item\.trend_id\)\?\.revision/);
 assert.match(js,/bulletin_already_requested/);
 assert.match(js,/bol-receipt/);
 const css=readFileSync(new URL("../web-source/styles.css",import.meta.url),"utf8");
 assert.match(css,/\.bol-receipt\{position:fixed/);
 assert.doesNotMatch(js,/setInterval\s*\(/);
});

test("only a same-origin BOL click queues a request; duplicate clicks cannot duplicate jobs",async()=>{
 const env={MARKS_DB:db()},clock=()=>1000000;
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
 const env={MARKS_DB:db()},opts={json,fetcher,clock:()=>1000000};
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
 const env={MARKS_DB:db()},opts={json,fetcher:dynamicFetch,clock:()=>1000000};
 const accepted=await userBulletin(request("POST",{selected:[one]}),env,{...opts,sameOrigin:()=>true});
 assert.equal(accepted.status,202);
 currentTop.items=[{...two,name:"Nueva tendencia",rank:1}];
 const ticket=await machineBulletin(request("GET",undefined,true),env,opts);
 assert.equal(ticket.body.state,"QUEUED");
 assert.deepEqual(ticket.body.selected,[{...one,snapshot:{rank:1,name:"Madrid",
  captured_at:"2026-11-22T17:50:00Z",explanation:"Dato inicial"}}]);
 assert.equal(freezeSelection([one],{items:[{...one,name:"Madrid",rank:1}]}).length,1);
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
 const env={MARKS_DB:db()},base={json,fetcher,clock:()=>1000000};
 const queued=await userBulletin(request("POST",{selected:[one]}),env,{...base,sameOrigin:()=>true});
 await machineBulletin(request("POST",{action:"start",request_id:queued.body.request_id},true),env,base);
 const early=await machineBulletin(request("POST",{action:"expire",request_id:queued.body.request_id},true),env,{...base,clock:()=>2000000});
 assert.equal(early.status,409);
 const late=await machineBulletin(request("POST",{action:"expire",request_id:queued.body.request_id},true),env,{...base,clock:()=>5000000});
 assert.equal(late.body.state,"INCIDENT");
});
