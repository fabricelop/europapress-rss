import test from "node:test";
import assert from "node:assert/strict";
import {validateMaster,projectMaster,actOnMaster,newsMasterPublicationCount,radarCoverageStatus} from "../src/news-master.js";

const t="2026-11-19T17:00:00Z";
const id="ttn2-"+"a".repeat(24);
const sources=Array.from({length:4},(_,i)=>({family:"family"+i,url:"https://source.example/"+i,source:"Fuente "+i}));
const sample=()=>({project:"ttittulares-v2",schema_version:1,kind:"master_news",observed_at:t,items:[{id,title:"Una noticia contrastada por cuatro medios",url:"https://original.example/a",verified_at:t,sources:sources.map(x=>({...x}))}]});

test("four distinct source families required",()=>{
 assert.equal(validateMaster(sample()).items.length,1);
 const invalid=sample();invalid.items[0].sources[3].family="family0";
 assert.throws(()=>validateMaster(invalid),/QUORUM/);
});

test("suppressed news disappears from the single master projection",()=>{
 const master=validateMaster(sample());
 assert.equal(projectMaster(master,[],new URLSearchParams()).total,1);
 assert.equal(projectMaster(master,[{event_id:id,suppressed_at:t}],new URLSearchParams()).total,0);
});

test("a red mark survives the shared projection and can be removed",()=>{
 const master=validateMaster(sample());
 assert.equal(projectMaster(master,[],new URLSearchParams()).items[0].marked_red,false);
 assert.equal(projectMaster(master,[{event_id:id,marked_red:1}],new URLSearchParams()).items[0].marked_red,true);
 assert.equal(projectMaster(master,[{event_id:id,marked_red:0}],new URLSearchParams()).items[0].marked_red,false);
});

test("news badge counts only stories newer than the newest red mark across all pages",()=>{
 const raw=sample();
 raw.items=Array.from({length:45},(_,i)=>({...raw.items[0],id:"ttn2-"+String(i).padStart(24,"0"),title:"Noticia número "+i,
  verified_at:new Date(Date.parse(t)-i*60000).toISOString()}));
 const master=validateMaster(raw);
 const redId=raw.items[3].id;
 const flags=[{event_id:redId,marked_red:1},{event_id:raw.items[35].id,marked_red:1}];
 assert.equal(projectMaster(master,flags).unmarked_since_last_red,3);
 assert.equal(projectMaster(master,flags,new URLSearchParams({page:"2"})).unmarked_since_last_red,3);
 assert.equal(projectMaster(master,flags,new URLSearchParams({q:"número 40"})).unmarked_since_last_red,3);
 assert.equal(projectMaster(master,[{event_id:raw.items[1].id,marked_red:1}]).unmarked_since_last_red,1);
 assert.equal(projectMaster(master,[]).unmarked_since_last_red,45);
 assert.equal(projectMaster(master,[...flags,{event_id:raw.items[0].id,suppressed_at:t}]).unmarked_since_last_red,2);
});

test("search works without editorial text or images",()=>{
 const view=projectMaster(validateMaster(sample()),[],new URLSearchParams({q:"cuatro"}));
 assert.equal(view.total,1);
 assert.equal(view.items[0].image,undefined);
 assert.equal(view.items[0].revision,undefined);
});

test("SUPRIMIR writes a single durable tombstone",async()=>{
 const previousFetch=globalThis.fetch;
 globalThis.fetch=async()=>({ok:true,text:async()=>JSON.stringify(sample())});
 const table=new Map();
 const db={prepare(sql){return {bind(...args){return {
   async first(){
    if(sql.startsWith("SELECT suppressed_at"))return table.get(args[0])||null;
    if(sql.startsWith("INSERT")){const [eventId,at]=args;table.set(eventId,{suppressed_at:at,published_at:null});return {event_id:eventId,action_at:at};}
    return null;
   },async all(){return {results:[]}}};},async run(){return {success:true}}};}};
 const request={method:"POST",headers:new Headers({"content-type":"application/json"}),json:async()=>({id,action:"suppress"})};
 try{
  const result=await actOnMaster(request,{MARKS_DB:db},{json:(body,status=200)=>({body,status}),sameOrigin:()=>true});
  assert.equal(result.status,200);
  assert.ok(table.get(id).suppressed_at);
  const duplicate=await actOnMaster(request,{MARKS_DB:db},{json:(body,status=200)=>({body,status}),sameOrigin:()=>true});
  assert.equal(duplicate.status,409);
 }finally{globalThis.fetch=previousFetch;}
});

test("PU records publication and activates R in the same write",async()=>{
 const previousFetch=globalThis.fetch;
 globalThis.fetch=async()=>({ok:true,text:async()=>JSON.stringify(sample())});
 const table=new Map();
 const db={prepare(sql){return {
  bind(...args){return {
   async first(){
    if(sql.startsWith("SELECT suppressed_at"))return table.get(args[0])||null;
    if(sql.startsWith("INSERT")){
     const [eventId,at]=args;
     table.set(eventId,{suppressed_at:null,published_at:at,marked_red:1});
     return {event_id:eventId,action_at:at};
    }
    return null;
   }
  };},
  async run(){return {success:true}}};}};
 const request={method:"POST",headers:new Headers(),json:async()=>({id,action:"published"})};
 try{
  const result=await actOnMaster(request,{MARKS_DB:db},{json:(body,status=200)=>({body,status}),sameOrigin:()=>true});
  assert.equal(result.status,200);
  assert.equal(result.body.marked_red,true);
  assert.ok(table.get(id).published_at);
  assert.equal(projectMaster(validateMaster(sample()),[{event_id:id,...table.get(id)}]).items[0].marked_red,true);
 }finally{globalThis.fetch=previousFetch;}
});


test("BOL PU survives a stale merged feed by rechecking the current BOL identity",async()=>{
 const previousFetch=globalThis.fetch;
 const bolId="ttn2-"+"b".repeat(24);
 const bolItem={
  id:bolId,origin:"trend_hourly",story_key:"marvel-trailer-doomsday-new-story",
  title:"Marvel presenta un nuevo tráiler de Vengadores",
  summary:"Un nuevo tráiler revela detalles de la película y sus protagonistas.",
  body:"La película prepara su estreno y presenta material nuevo. ".repeat(15),
  x_text:"Marvel presenta el tráiler oficial con material nuevo sobre la película y sus personajes.",
  new_fact:"La película ha presentado el nuevo tráiler con detalles inéditos.",
  trend_ids:["trv2-"+"c".repeat(24)],verified_at:t,image_url:null,
  source_evidence:[
   {url:"https://elpais.com/cultura/a",publisher:"El País",title:"Primer avance y nuevos detalles"},
   {url:"https://theguardian.com/film/b",publisher:"The Guardian",title:"Marvel's latest trailer"}
  ]
 };
 let verified=0, writes=0;
 globalThis.fetch=async url=>{
  const target=String(url);
  if(target.includes("master-news.json"))return {ok:true,text:async()=>JSON.stringify(sample())};
  if(target.includes("fresh_action_verify=")){
   verified++;
   return {ok:true,text:async()=>JSON.stringify({project:"ttittulares-v2",schema_version:1,kind:"trend_hourly_news",items:[bolItem]})};
  }
  // This is the previous cached BOL feed, still missing the newly written item.
  return {ok:true,text:async()=>JSON.stringify({project:"ttittulares-v2",schema_version:1,kind:"trend_hourly_news",items:[]})};
 };
 const db={prepare(sql){return {
  bind(...args){return {async first(){
   if(sql.startsWith("SELECT suppressed_at"))return null;
   if(sql.startsWith("INSERT")){writes++;return {event_id:args[0],action_at:t};}
   return null;
  }};},
  async run(){return {success:true}}
 };}};
 const request={method:"POST",headers:new Headers(),json:async()=>({id:bolId,action:"published"})};
 try{
  const result=await actOnMaster(request,{MARKS_DB:db},{json:(body,status=200)=>({body,status}),sameOrigin:()=>true});
  assert.equal(result.status,200);
  assert.equal(result.body.id,bolId);
  assert.equal(result.body.marked_red,true);
  assert.equal(verified,1);
  assert.equal(writes,1);
 }finally{globalThis.fetch=previousFetch;}
});

test("PU cannot falsely label a BOL item deleted when GitHub freshness check fails",async()=>{
 const previousFetch=globalThis.fetch;
 globalThis.fetch=async url=>{
  if(String(url).includes("master-news.json"))return {ok:true,text:async()=>JSON.stringify(sample())};
  if(String(url).includes("fresh_action_verify="))return {ok:false,status:503,text:async()=>""};
  return {ok:true,text:async()=>JSON.stringify({project:"ttittulares-v2",schema_version:1,kind:"trend_hourly_news",items:[]})};
 };
 let writes=0;
 const db={prepare(){return {bind(){return {async first(){writes++;return null;}}},async run(){writes++;}}}};
 const request={method:"POST",headers:new Headers(),json:async()=>({id:"ttn2-"+"b".repeat(24),action:"published"})};
 try{
  const result=await actOnMaster(request,{MARKS_DB:db},{json:(body,status=200)=>({body,status}),sameOrigin:()=>true});
  assert.equal(result.status,503);
  assert.equal(result.body.error,"news_identity_verification_unavailable");
  assert.equal(writes,0);
 }finally{globalThis.fetch=previousFetch;}
});


test("news list and badge use durable arrivals, not verification or source dates",()=>{
 const raw=sample(), a=raw.items[0], late={...a,id:"ttn2-"+"b".repeat(24),title:"Noticia incorporada más tarde",
  verified_at:"2026-11-18T12:00:00Z",arrived_at:"2026-11-19T18:00:00Z",arrival_source:"feed_commit"};
 raw.items=[a,late];
 const validated=validateMaster(raw);
 const view=projectMaster(validated,[{event_id:a.id,marked_red:1}]);
 assert.deepEqual(view.items.map(x=>x.id),[late.id,a.id]);
 assert.equal(view.unmarked_since_last_red,1);
 assert.equal(view.items[0].verified_at,late.verified_at);
 assert.equal(view.items[0].arrived_at,late.arrived_at);
 assert.equal(view.items[1].arrival_source,"legacy_verification");
 assert.equal(view.items[1].arrived_at,a.verified_at);
 assert.equal(projectMaster(validated,[{event_id:late.id,suppressed_at:t}]).items[0].id,a.id);
 assert.equal(projectMaster(validated,[{event_id:late.id,marked_red:1,published_at:t}]).items[0].published_at,t);
});
test("invalid or earlier arrival does not replace the verification timestamp",()=>{
 const raw=sample();
 raw.items[0].arrived_at="2026-11-17T17:00:00Z";
 raw.items[0].arrival_source="feed_commit";
 assert.equal(validateMaster(raw).items[0].arrived_at,t);
});

test("private sin R filter spans all pages and preserves both the badge and flags",()=>{
 const raw=sample(),seed=raw.items[0];
 raw.items=Array.from({length:85},(_,i)=>({...seed,id:"ttn2-"+String(i).padStart(24,"0"),
  title:"Noticia número "+i,verified_at:new Date(Date.parse(t)-i*60000).toISOString()}));
 const master=validateMaster(raw);
 const flags=raw.items.filter((_,i)=>i%3===0).map(x=>({event_id:x.id,marked_red:1}));
 flags.push({event_id:raw.items[2].id,suppressed_at:t});
 const before=JSON.stringify(flags),privateView={privateView:true};
 const all=projectMaster(master,flags,new URLSearchParams(),privateView);
 const q=new URLSearchParams({without_r:"1"});
 const first=projectMaster(master,flags,q,privateView);
 const second=projectMaster(master,flags,new URLSearchParams({without_r:"1",page:"2"}),privateView);
 assert.equal(all.total,84);
 assert.equal(all.pages,3);
 assert.equal(first.total,55);
 assert.equal(first.pages,2);
 assert.equal(first.items.length,40);
 assert.equal(second.items.length,15);
 assert.ok([...first.items,...second.items].every(x=>!x.marked_red));
 assert.equal(new Set([...first.items,...second.items].map(x=>x.id)).size,55);
 assert.ok(second.items.some(x=>x.id===raw.items[83].id));
 assert.equal(first.unmarked_since_last_red,all.unmarked_since_last_red);
 assert.equal(second.unmarked_since_last_red,all.unmarked_since_last_red);
 assert.equal(projectMaster(master,flags,new URLSearchParams({without_r:"1",q:"número 3"}),privateView).items.some(x=>x.marked_red),false);
 assert.equal(projectMaster(master,flags,new URLSearchParams({without_r:"1",q:"número 0"}),privateView).total,0);
 assert.equal(projectMaster(master,flags,q).total,all.total,"public projection must ignore private filter");
 assert.deepEqual(projectMaster(master,flags,new URLSearchParams(),privateView),all);
 assert.equal(JSON.stringify(flags),before);
});

test("sin R filter includes BOL rows and respects existing suppression",()=>{
 const radar=validateMaster(sample()), item=radar.items[0];
 const bol={...item,id:"ttn2-"+"b".repeat(24),origin:"trend_hourly",title:"Noticia de BOL"};
 const master={...radar,items:[item,bol]};
 const params=new URLSearchParams({without_r:"1"}), options={privateView:true};
 assert.deepEqual(projectMaster(master,[{event_id:id,marked_red:1}],params,options).items.map(x=>x.id),[bol.id]);
 assert.equal(projectMaster(master,[{event_id:id,marked_red:1},{event_id:bol.id,marked_red:1}],params,options).total,0);
 assert.deepEqual(projectMaster(master,[{event_id:bol.id,marked_red:1}],params,options).items.map(x=>x.id),[id]);
});

test("an identical red action is confirmed without rewriting authoritative flags",async()=>{
 const previousFetch=globalThis.fetch;
 globalThis.fetch=async()=>({ok:true,text:async()=>JSON.stringify(sample())});
 let writes=0,lookups=0;
 const db={prepare(sql){return {
  bind(){return {async first(){
   if(sql.startsWith("SELECT suppressed_at")){lookups++;return {suppressed_at:null,published_at:null,marked_red:1};}
   writes++;throw Error("unexpected write");
  }};},async run(){return {success:true}}
 };}};
 const request={method:"POST",headers:new Headers(),json:async()=>({id,action:"red",value:true})};
 try{
  const result=await actOnMaster(request,{MARKS_DB:db},{json:(body,status=200)=>({body,status}),sameOrigin:()=>true});
  assert.equal(result.status,200);
  assert.equal(result.body.marked_red,true);
  assert.equal(lookups,1);
  assert.equal(writes,0);
 }finally{globalThis.fetch=previousFetch;}
});

const coverageFixture=()=>({schema_version:1,observed_at:t,minimum_general_sources:3,
 sources:[...Array.from({length:4},(_,i)=>({name:"Medio "+i,family:"family"+i,type:"general",state:"ok",fallback:i===0})),
 {name:"Deporte",family:"sport",type:"sport",state:"failed",fallback:false}]});
test("radar coverage counts actual independent families, failures and alternative routes",()=>{
 const c=coverageFixture();let h=radarCoverageStatus(c,t,Date.parse(t)+60000);
 assert.equal(h.state,"COMPLETE");assert.equal(h.general_ok,4);assert.equal(h.families_ok,4);
 assert.equal(h.sources_ok,4);assert.equal(h.sources_total,5);
 assert.equal(h.sources[0].fallback,true);
 c.sources[3].state="failed";h=radarCoverageStatus(c,t,Date.parse(t));
 assert.equal(h.state,"DEGRADED");assert.equal(h.general_ok,3);assert.equal(h.families_ok,3);
 c.sources[3].state="ok";c.sources[3].family="family0";
 assert.equal(radarCoverageStatus(c,t,Date.parse(t)).state,"DEGRADED");
});
test("coverage freshness is independent of historical source success",()=>{
 const c=coverageFixture(),now=Date.parse(t);
 assert.equal(radarCoverageStatus(c,t,now+19*60000).freshness,"RECENT");
 assert.equal(radarCoverageStatus(c,t,now+20*60000).freshness,"DELAYED");
 assert.equal(radarCoverageStatus(c,t,now+40*60000).freshness,"STALE");
 assert.equal(radarCoverageStatus(c,t,now-6*60000).freshness,"UNKNOWN");
 assert.equal(radarCoverageStatus(null,t,now).state,"UNKNOWN");
});
test("malformed or mismatched coverage cannot break master or report healthy",()=>{
 for(const c of [null,{...coverageFixture(),observed_at:"2026-11-18T17:00:00Z"},
  {...coverageFixture(),sources:[...coverageFixture().sources,...coverageFixture().sources]},
  {...coverageFixture(),minimum_general_sources:20}]){
  const raw={...sample(),radar_coverage:c},m=validateMaster(raw);
  assert.equal(m.items.length,1);assert.equal(m.radar_coverage,undefined);
  assert.equal(projectMaster(m,[],new URLSearchParams(),{privateView:true}).radar_health.state,"UNKNOWN");
 }
});
test("coverage is private, not affected by search pagination or marks",()=>{
 const master=validateMaster({...sample(),radar_coverage:coverageFixture()});
 const options={privateView:true};
 const full=projectMaster(master,[],new URLSearchParams(),options);
 const filtered=projectMaster(master,[{event_id:id,suppressed_at:t}],new URLSearchParams({q:"missing"}),options);
 assert.equal(filtered.total,0);assert.equal(full.radar_health.general_ok,filtered.radar_health.general_ok);
 const publicView=projectMaster(master,[],new URLSearchParams());
 assert.equal(publicView.radar_coverage,undefined);assert.equal(publicView.radar_health,undefined);
 assert.equal(full.radar_coverage,undefined);
});
