import test from "node:test";
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {trendDelayUser,trendDelayMachine,projectTrendDelays} from "../src/trend-delay.js";
import {radarInvUser,radarInvMachine,attachRadarInv} from "../src/radar-inv.js";

// Real SQLite statements with only the small D1 API adapter; no network or production data.
function database(){
 const sql=new DatabaseSync(":memory:");
 sql.exec("CREATE TABLE red_marks(trend_id TEXT PRIMARY KEY,entered_top30_at TEXT); CREATE TABLE re_requests(trend_id TEXT,base_revision INTEGER); CREATE TABLE news_master_flags(event_id TEXT PRIMARY KEY,suppressed_at TEXT,published_at TEXT);");
 const prepared=(q,args=[])=>({bind(...v){return prepared(q,v)},async first(){return sql.prepare(q).get(...args)||null},async all(){return {results:sql.prepare(q).all(...args)}},async run(){return {meta:sql.prepare(q).run(...args)}}});
 const db={prepare:prepared,async batch(items){sql.exec("BEGIN");try{const results=[];for(const x of items)results.push(await x.run());sql.exec("COMMIT");return results}catch(e){sql.exec("ROLLBACK");throw e}}};
 return {sql,db};
}
const json=(data,status=200)=>Response.json(data,{status});
const request=body=>new Request("https://example.test/api",{method:"POST",body:JSON.stringify(body),headers:{"Content-Type":"application/json"}});
const id="trv2-"+"a".repeat(24),entry="2026-12-02T18:00:00.000Z",now=Date.parse("2026-12-02T20:00:00.000Z");
const base={trend_id:id,revision:1,entered_top30_at:entry};
function ranking(){
 return [{...base,status:"explicada",explanation:"Texto anterior",image_available:true},...Array.from({length:29},(_,i)=>({trend_id:"trv2-"+(i+2).toString(16).padStart(24,"0"),revision:1,entered_top30_at:entry,status:"pendiente"}))];
}
test("DELAY D1: lease exclusion, preserve text, cancel, timed due and new revision",async()=>{
 const {sql,db}=database();const env={MARKS_DB:db,TREND_DELAY_ENABLED:"YES"};let items=ranking();
 const user=async(body,t=now)=>(await trendDelayUser(request(body),env,{json,sameOrigin:()=>true,ranking:async()=>items,now:t})).json();
 const machine=async(body,t=now)=>(await trendDelayMachine(request(body),env,{json,authorized:async()=>true,ranking:async()=>items,now:t})).json();
 const lease=await machine({action:"lease",...base,kind:"text"});
 assert.equal(lease.state,"LEASED");
 const set={action:"set",...base,until:new Date(now+60000).toISOString()};
 assert.equal((await user(set)).error,"delay_busy_or_marked");
 await machine({action:"release",...base,kind:"text",token:lease.token});
 const first=await user(set);assert.equal(first.state,"WAITING");
 const view=await projectTrendDelays(env,{items:structuredClone(items)});
 assert.equal(view.items[0].explanation,"Texto anterior");assert.equal(view.items[0].image_available,true);assert.equal(view.items[0].delay.state,"WAITING");
 assert.equal((await machine({action:"lease",...base,kind:"image"})).state,"BLOCKED");
 assert.equal((await user({...base,action:"cancel",request_id:first.request_id})).state,"CANCELLED");
 assert.equal((await machine({action:"poll"})).delays.length,0);
 const second=await user(set);assert.equal(second.state,"WAITING");
 assert.equal((await machine({action:"poll"})).delays[0].state,"WAITING");
 assert.equal((await machine({action:"poll"},now+61000)).delays[0].state,"DUE");
 assert.equal((await machine({action:"poll"},now+62000)).delays[0].request_id,second.request_id);
 assert.equal((await machine({action:"lease",...base,kind:"text"})).state,"BLOCKED");
 items[0].revision=2;
 assert.equal((await machine({action:"poll"},now+63000)).delays.length,0);
 assert.equal(sql.prepare("SELECT state FROM trend_delay_v1 WHERE trend_id=?").get(id).state,"APPLIED");
 assert.equal((await machine({action:"lease",...base,revision:2,kind:"text"})).state,"LEASED");
 sql.close();
});
test("DELAY D1: R cancels a waiting delay; an obsolete request cannot finish it",async()=>{
 const {sql,db}=database(),env={MARKS_DB:db,TREND_DELAY_ENABLED:"YES"};
 const options={json,sameOrigin:()=>true,ranking:async()=>ranking(),now};
 const set=await (await trendDelayUser(request({...base,action:"set",until:new Date(now+60000).toISOString()}),env,options)).json();
 assert.equal(set.state,"WAITING");
 sql.prepare("INSERT INTO red_marks VALUES(?,?)").run(id,new Date(now).toISOString());
 assert.equal(sql.prepare("SELECT state FROM trend_delay_v1").get().state,"CANCELLED");
 const finish=await trendDelayUser(request({...base,action:"finish",request_id:set.request_id}),env,options);
 assert.equal(finish.status,409);
 sql.close();
});
const radarId="ttn2-"+"b".repeat(24);
const radar={id:radarId,title:"Noticia de prueba para investigar",verified_at:entry,url:"https://one.example/news",sources:Array.from({length:4},(_,i)=>({source:"Medio "+i,family:"family"+i,title:"Titular",url:"https://source"+i+".example/news"}))};
test("INV D1: exact claim, one running job, receipt and private overlay; no publication",async()=>{
 const {sql,db}=database(),env={MARKS_DB:db,RADAR_INV_ENABLED:"YES"};
 const readRadar=async key=>key===radarId?radar:null;
 const user=async body=>radarInvUser(request(body),env,{json,sameOrigin:()=>true,readRadar,now});
 const machine=async body=>radarInvMachine(request(body),env,{json,authorized:async()=>true,readRadar,now});
 const first=await user({event_id:radarId,base_verified_at:entry});assert.equal(first.status,202);
 assert.equal((await user({event_id:radarId,base_verified_at:entry})).status,409);
 const claim=await (await machine({action:"claim"})).json();assert.equal(claim.state,"RUNNING");
 assert.equal((await (await machine({action:"claim"})).json()).state,"IDLE");
 const result={event_id:radarId,request_id:claim.request_id,base_verified_at:entry,title:"Titular contrastado para el ensayo",summary:"Resumen de prueba con dos fuentes independientes y hechos comprobados.",body:"Texto editorial de prueba para validar la persistencia. ".repeat(10).trim(),x_text:"Texto de prueba para compartir sin publicar.",source_evidence:[{publisher:"Medio Uno",title:"Noticia de referencia",url:"https://first.example/news",supports:"Acredita el hecho de prueba"},{publisher:"Medio Dos",title:"Segunda noticia",url:"https://second.test/news",supports:"Acredita el segundo hecho"}]};
 const payload={action:"finish",request_id:claim.request_id,claim_token:claim.claim_token,result};
 assert.equal((await machine({...payload,claim_token:"00000000-0000-0000-0000-000000000000"})).status,409);
 const done=await (await machine(payload)).json();assert.equal(done.state,"PERSISTED");assert.equal(done.publication_sent,false);
 assert.equal((await (await machine(payload)).json()).state,"PERSISTED");
 const overlay=await attachRadarInv(db,[radar]);assert.equal(overlay[0].radar_inv.result.title,result.title);assert.equal(overlay[0].title,radar.title);
 assert.equal(sql.prepare("SELECT count(*) n FROM news_master_flags").get().n,0);
 sql.close();
});

test("INV D1: source failure and stale identity are distinct, no order saved",async()=>{
 const {sql,db}=database(),env={MARKS_DB:db,RADAR_INV_ENABLED:"YES"};
 const options={json,sameOrigin:()=>true,now};
 const body={event_id:radarId,base_verified_at:entry};
 const unavailable=await radarInvUser(request(body),env,{...options,readRadar:async()=>{throw Error("test");}});
 assert.equal(unavailable.status,503);assert.equal((await unavailable.json()).error,"radar_inv_source_unavailable");
 const stale=await radarInvUser(request(body),env,{...options,readRadar:async()=>({...radar,verified_at:new Date(now).toISOString()})});
 assert.equal(stale.status,409);assert.equal((await stale.json()).error,"radar_inv_stale");
 assert.equal(sql.prepare("SELECT count(*) n FROM sqlite_master WHERE name='radar_inv_orders'").get().n,0);
 const forbidden=await radarInvUser(request(body),env,{...options,sameOrigin:()=>false,readRadar:async()=>radar});
 assert.equal(forbidden.status,405);sql.close();
});

test("DELAY poll: unavailable ranking blocks delayed row only, never exports unverified due refresh",async()=>{
 const {sql,db}=database(),env={MARKS_DB:db,TREND_DELAY_ENABLED:"YES"};
 const first=await (await trendDelayUser(request({...base,action:"set",until:new Date(now+60000).toISOString()}),env,{json,sameOrigin:()=>true,ranking:async()=>ranking(),now})).json();
 assert.equal(first.state,"WAITING");
 const options={json,authorized:async()=>true,ranking:async()=>{throw Error("RANKING_STALE");},now:now+61000};
 const fallback=await (await trendDelayMachine(request({action:"poll"}),env,options)).json();
 assert.equal(fallback.state,"READY");assert.equal(fallback.ranking_state,"UNAVAILABLE");assert.equal(fallback.delays.length,1);assert.equal(fallback.delays[0].state,"WAITING");
 assert.equal(sql.prepare("SELECT state FROM trend_delay_v1").get().state,"WAITING");
 const blocked=await (await trendDelayMachine(request({action:"lease",...base,kind:"text"}),env,options)).json();
 assert.equal(blocked.state,"BLOCKED");
 const other=ranking()[1];
 const allowed=await (await trendDelayMachine(request({action:"lease",trend_id:other.trend_id,revision:1,kind:"text"}),env,options)).json();
 assert.equal(allowed.state,"LEASED");
 const fresh=await (await trendDelayMachine(request({action:"poll"}),env,{...options,ranking:async()=>ranking()})).json();
 assert.equal(fresh.delays[0].state,"DUE");
 const dueFallback=await (await trendDelayMachine(request({action:"poll"}),env,options)).json();
 assert.equal(dueFallback.delays[0].state,"WAITING");assert.equal(dueFallback.delays[0].hints,undefined);
 assert.equal(sql.prepare("SELECT state FROM trend_delay_v1").get().state,"DUE");
 sql.close();
});
