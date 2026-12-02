import {radarInvEnabled,attachRadarInv} from "./radar-inv.js";
// The radar master remains independent and unchanged. A second, isolated
// hourly feed may add researched trend-derived articles; no legacy jobs.
import {evolutionEnabled,bolOrderProjection,readBolOrders,queueBolOrder} from "./bol-news-controls.js";
import {relatePage} from "./news-related.js";
const MASTER_URL="https://raw.githubusercontent.com/fabricelop/europapress-rss/ttactualidad-v2-radar-live/v2/ttittulares/state/radar/master-news.json";
const HOURLY_URL="https://raw.githubusercontent.com/fabricelop/europapress-rss/feature/ttactualidad-v2-clean/v2/ttittulares/state/trend-hourly-news.json";
const IMAGE_PREFIX="https://raw.githubusercontent.com/fabricelop/europapress-rss/feature/ttactualidad-v2-clean/v2/ttendencias/generated-images/";
// Site news routes are stable per BOL news ID; source URLs remain evidence only.
const BOL_NEWS_PERMALINK_BASE="https://ttactualidad.rainyraven22.chatgpt.site/noticias/";
const ID=/^ttn2-[a-f0-9]{24}$/;
const TREND=/^trv2-[a-f0-9]{24}$/;
const KEY=/^[a-z0-9][a-z0-9-]{9,119}$/;
const DAY=86400000;
const PUBLICATION_LIMIT=51;
let masterTableReady=false;
const validArrival=v=>typeof v==="string"&&Number.isFinite(Date.parse(v));
function arrivalFields(row){
 const explicit=validArrival(row.arrived_at)&&Date.parse(row.arrived_at)>=Date.parse(row.verified_at);
 return {arrived_at:explicit?row.arrived_at:row.verified_at,
  arrival_source:explicit&&row.arrival_source==="feed_commit"?"feed_commit":"legacy_verification"};
}
const newestArrivalFirst=(a,b)=>Date.parse(b.arrived_at||b.verified_at)-Date.parse(a.arrived_at||a.verified_at)||Date.parse(b.verified_at)-Date.parse(a.verified_at)||a.id.localeCompare(b.id);

// Health is optional on older feeds. Never turn absent or inconsistent
// metadata into a healthy result, and never fail the news list because of it.
export function validateRadarCoverage(raw,observedAt){
 if(raw?.schema_version!==1||raw.observed_at!==observedAt||
    typeof observedAt!=="string"||!Number.isFinite(Date.parse(observedAt))||
    !Array.isArray(raw.sources)||raw.sources.length<1||raw.sources.length>100)return null;
 const names=new Set(),sources=[];
 for(const row of raw.sources){
  if(typeof row?.name!=="string"||!row.name.trim()||row.name.length>120||names.has(row.name)||
     typeof row.family!=="string"||!row.family.trim()||row.family.length>120||
     !["general","sport","discovery","social"].includes(row.type)||
     !["ok","degraded","failed","not_checked"].includes(row.state)||
     typeof row.fallback!=="boolean"||(row.fallback&&row.state!=="ok"))return null;
  names.add(row.name);
  sources.push({name:row.name,family:row.family,type:row.type,state:row.state,fallback:row.fallback});
 }
 const general=sources.filter(x=>x.type==="general"),minimum=raw.minimum_general_sources;
 if(!Number.isSafeInteger(minimum)||minimum<1||minimum>general.length)return null;
 return {schema_version:1,observed_at:observedAt,minimum_general_sources:minimum,sources};
}
export function radarCoverageStatus(raw,observedAt,now=Date.now()){
 const stamp=typeof observedAt==="string"?Date.parse(observedAt):NaN;
 const age=Number.isFinite(stamp)&&stamp<=now+300000?Math.max(0,Math.floor((now-stamp)/60000)):null;
 const freshness=age===null?"UNKNOWN":age>=40?"STALE":age>=20?"DELAYED":"RECENT";
 const coverage=validateRadarCoverage(raw,observedAt);
 if(!coverage)return {freshness,age_minutes:age,state:"UNKNOWN"};
 const general=coverage.sources.filter(s=>s.type==="general"),ok=general.filter(s=>s.state==="ok");
 const totalFamilies=new Set(general.map(s=>s.family)).size,okFamilies=new Set(ok.map(s=>s.family)).size;
 const state=ok.length<coverage.minimum_general_sources||okFamilies<4?"DEGRADED":ok.length<general.length?"PARTIAL":"COMPLETE";
 return {freshness,age_minutes:age,state,observed_at:observedAt,
  general_total:general.length,general_ok:ok.length,families_total:totalFamilies,families_ok:okFamilies,
  minimum_general_sources:coverage.minimum_general_sources,
  sources_total:coverage.sources.length,sources_ok:coverage.sources.filter(s=>s.state==="ok").length,
  sources:coverage.sources};
}

export function validateMaster(raw){
 if(raw?.project!=="ttittulares-v2"||raw.schema_version!==1||raw.kind!=="master_news"||!Array.isArray(raw.items))
  throw Error("MASTER_NEWS_INVALID");
 const seen=new Set();
 const items=[];
 for(const row of raw.items){
  if(!ID.test(row?.id||"")||seen.has(row.id)||typeof row.title!=="string"||!row.title.trim()||row.title.length>500||
     typeof row.url!=="string"||!row.url.startsWith("https://")||
     !Array.isArray(row.sources)||row.sources.length<4||!Number.isFinite(Date.parse(row.verified_at)))
   throw Error("MASTER_NEWS_ROW_INVALID");
  const families=new Set();
  for(const source of row.sources){
   if(typeof source.family!=="string"||typeof source.url!=="string"||!source.url.startsWith("https://"))
    throw Error("MASTER_NEWS_SOURCE_INVALID");
   families.add(source.family);
  }
  if(families.size<4)throw Error("MASTER_NEWS_QUORUM_INVALID");
  seen.add(row.id);
  items.push({id:row.id,title:row.title,url:row.url,verified_at:row.verified_at,...arrivalFields(row),
   first_seen_at:row.first_seen_at||row.verified_at,last_seen_at:row.last_seen_at||row.verified_at,
   source_count:families.size,sources:row.sources});
 }
 const radar_coverage=validateRadarCoverage(raw.radar_coverage,raw.observed_at);
 return {project:"ttittulares-v2",schema_version:1,kind:"master_news",observed_at:raw.observed_at,items,...(radar_coverage?{radar_coverage}:{})};
}

export async function fetchMaster(fetcher=fetch){
 const response=await fetcher(MASTER_URL,{headers:{Accept:"application/json"},cf:{cacheTtl:60,cacheEverything:true}});
 if(!response.ok)throw Error("MASTER_NEWS_SOURCE_UNAVAILABLE");
 const content=await response.text();
 if(content.length>8000000)throw Error("MASTER_NEWS_TOO_LARGE");
 return validateMaster(JSON.parse(content));
}

export function validateHourly(raw){
 if(raw?.project!=="ttittulares-v2"||raw.schema_version!==1||raw.kind!=="trend_hourly_news"||!Array.isArray(raw.items)||raw.items.length>3000)
  throw Error("HOURLY_NEWS_INVALID");
 const ids=new Set(),keys=new Set(),items=[];
 for(const x of raw.items){
  if(!ID.test(x?.id||"")||!KEY.test(x?.story_key||"")||ids.has(x.id)||keys.has(x.story_key)||x.origin!=="trend_hourly"||
     typeof x.title!=="string"||x.title.length<25||x.title.length>200||
     typeof x.summary!=="string"||x.summary.length<40||x.summary.length>280||
     typeof x.body!=="string"||x.body.length<500||x.body.length>4500||
     typeof x.x_text!=="string"||x.x_text.length<30||x.x_text.length>250||
     typeof x.new_fact!=="string"||x.new_fact.length<30||
     !Number.isFinite(Date.parse(x.verified_at))||!Array.isArray(x.trend_ids)||!x.trend_ids.length||
     x.trend_ids.length>30||!x.trend_ids.every(id=>TREND.test(id))||
     !Array.isArray(x.source_evidence)||x.source_evidence.length<2||x.source_evidence.length>12)
   throw Error("HOURLY_NEWS_ROW_INVALID");
  const families=new Set(),sources=[];
  for(const source of x.source_evidence){
   if(typeof source?.url!=="string"||!source.url.startsWith("https://")||
      typeof source.publisher!=="string"||typeof source.title!=="string")throw Error("HOURLY_NEWS_EVIDENCE_INVALID");
   let parsed;try{parsed=new URL(source.url);}catch{throw Error("HOURLY_NEWS_EVIDENCE_INVALID");}
   if(parsed.username||parsed.password||parsed.hash||parsed.port||!["https:"].includes(parsed.protocol))throw Error("HOURLY_NEWS_EVIDENCE_INVALID");
   const pieces=parsed.hostname.replace(/^www\./,"").split(".");
   families.add(pieces.slice(-2).join("."));
   sources.push({source:source.publisher,family:parsed.hostname,title:source.title,url:source.url});
  }
  if(families.size<2)throw Error("HOURLY_NEWS_EVIDENCE_NOT_INDEPENDENT");
  if(x.image_url!==null&&x.image_url!==undefined&&
     (typeof x.image_url!=="string"||!x.image_url.startsWith(IMAGE_PREFIX)||
      !/^trv2-[a-f0-9]{24}(?:-r[1-9][0-9]*-[a-f0-9]{24}\.(?:png|jpg|webp)|\.image)$/.test(x.image_url.slice(IMAGE_PREFIX.length))))
   throw Error("HOURLY_NEWS_IMAGE_INVALID");
  ids.add(x.id);keys.add(x.story_key);
  items.push({id:x.id,origin:"trend_hourly",story_key:x.story_key,title:x.title,
   summary:x.summary,body:x.body,x_text:x.x_text,new_fact:x.new_fact,
   trend_ids:x.trend_ids,verified_at:x.verified_at,...arrivalFields(x),first_seen_at:Number.isFinite(Date.parse(x.first_verified_at))&&Date.parse(x.first_verified_at)<=Date.parse(x.verified_at)?x.first_verified_at:x.verified_at,
   last_seen_at:x.verified_at,url:sources[0].url,
   permalink:BOL_NEWS_PERMALINK_BASE+x.id,source_count:families.size,
   sources,image_url:x.image_url||null});
 }
 return items;
}

// Private, click-only same-origin BOL image read. Browsers on V2 have a
// self-only connect-src CSP, so they must NEVER fetch raw.githubusercontent.com
// directly. Resolve images through the validated BOL feed, not client URLs.
// Does not touch D1, publication state, or any image visibility preference.
export async function readBolImage(request,{fetcher=fetch}={}){
 const failure=(message,status)=>new Response(JSON.stringify({error:message}),{
  status,headers:{"Content-Type":"application/json; charset=utf-8",
                  "Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}});
 if(request.method!=="GET")return failure("method_not_allowed",405);
 const path=new URL(request.url).pathname;
 const match=/^\/api\/news-master-image\/(ttn2-[a-f0-9]{24})$/.exec(path);
 if(!match)return failure("invalid_news_identity",400);
 try{
  const feedResponse=await fetcher(HOURLY_URL,{headers:{Accept:"application/json"},
   cf:{cacheTtl:60,cacheEverything:true}});
  if(!feedResponse.ok)return failure("bol_feed_unavailable",503);
  const raw=await feedResponse.text();
  if(raw.length>8000000)return failure("bol_feed_unavailable",503);
  const item=validateHourly(JSON.parse(raw)).find(x=>x.id===match[1]);
  if(!item?.image_url)return failure("bol_image_not_available",404);
  const file=item.image_url.slice(IMAGE_PREFIX.length);
  const pinned=/^(trv2-[a-f0-9]{24})-r[1-9][0-9]*-([a-f0-9]{24})\.(png|jpg|webp)$/.exec(file);
  const stable=/^(trv2-[a-f0-9]{24})\.image$/.exec(file);
  if((!pinned&&!stable)||!item.trend_ids.includes((pinned||stable)[1]))
   return failure("bol_image_identity_invalid",404);
  // Only a pinned, validated GitHub original is fetched; no user URL, redirect
  // parameter, arbitrary GitHub path, or browser cross-origin request.
  const upstream=await fetcher(item.image_url,{headers:{Accept:"image/*"},
   cf:{cacheTtl:pinned?300:0,cacheEverything:!!pinned}});
  if(!upstream.ok)return failure("bol_image_missing",404);
  const buffer=await upstream.arrayBuffer();
  if(buffer.byteLength<100000||buffer.byteLength>8388608)
   return failure("bol_image_size_invalid",502);
  const bytes=new Uint8Array(buffer);
  const png=bytes.slice(0,8).every((value,i)=>value===[137,80,78,71,13,10,26,10][i]);
  const jpg=bytes[0]===255&&bytes[1]===216&&bytes[2]===255;
  const webp=String.fromCharCode(...bytes.slice(0,4))==="RIFF"&&
   String.fromCharCode(...bytes.slice(8,12))==="WEBP";
  const mime=png?"image/png":jpg?"image/jpeg":webp?"image/webp":null;
  const extension={"image/png":"png","image/jpeg":"jpg","image/webp":"webp"}[mime];
  if(!mime||(pinned&&pinned[3]!==extension))
   return failure("bol_image_format_invalid",502);
  if(pinned){
   const digest=new Uint8Array(await crypto.subtle.digest("SHA-256",buffer));
   const hash=[...digest].map(x=>x.toString(16).padStart(2,"0")).join("");
   if(!hash.startsWith(pinned[2]))return failure("bol_image_integrity_invalid",502);
  }
  return new Response(buffer,{status:200,headers:{
   "Content-Type":mime,"Cache-Control":"private, no-store, max-age=0",
   "X-Content-Type-Options":"nosniff","Cross-Origin-Resource-Policy":"same-origin",
   "Content-Disposition":"inline"}});
 }catch{
  return failure("bol_image_read_unavailable",503);
 }
}

export function mergeHourly(master,hourly){
 const ids=new Set(master.items.map(x=>x.id));
 const titleKey=t=>String(t||"").normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase().replace(/[^a-z0-9]+/g," ").trim();
 // A short radar alert must not hide a long, independently researched BOL article.
 // Only deduplicate BOL articles against other BOL articles.
 const bolTitles=new Set(master.items.filter(x=>x.origin==="trend_hourly").map(x=>titleKey(x.title)));
 const additions=[];
 for(const row of hourly){
  if(ids.has(row.id)||bolTitles.has(titleKey(row.title)))continue;
  ids.add(row.id);bolTitles.add(titleKey(row.title));additions.push(row);
 }
 return {...master,items:[...master.items,...additions].sort(newestArrivalFirst)};
}

export async function currentRadarArticle(id,fetcher=fetch){
 const response=await fetcher(MASTER_URL+"?inv_verify="+Date.now(),{headers:{Accept:"application/json"},cf:{cacheTtl:0}});
 if(!response.ok)throw Error("RADAR_ACTION_SOURCE_UNAVAILABLE");
 const raw=await response.text();if(raw.length>8000000)throw Error("RADAR_ACTION_SOURCE_TOO_LARGE");
 return validateMaster(JSON.parse(raw)).items.find(x=>x.id===id)||null;
}
export async function fetchCombined(fetcher=fetch){
 const master=await fetchMaster(fetcher);
 let additional=[];
 try{
  const response=await fetcher(HOURLY_URL,{headers:{Accept:"application/json"},cf:{cacheTtl:60,cacheEverything:true}});
  if(response.ok){const raw=await response.text();if(raw.length<=8000000)additional=validateHourly(JSON.parse(raw));}
 }catch{} // Missing/not-yet-deployed hourly feed NEVER breaks the live radar.
 return mergeHourly(master,additional);
}

// PU/R/SUPRIMIR must not treat a stale or missing cached BOL feed as proof
// that a long-form BOL article was removed. A single authoritative recheck
// runs ONLY on a missing ID, never during ordinary page loads.
export async function verifyCurrentBOLId(id,fetcher=fetch){
 return Boolean(await currentBolArticle(id,fetcher));
}
export async function currentBolArticle(id,fetcher=fetch){
 const response=await fetcher(HOURLY_URL+"?fresh_action_verify="+Date.now(),{
  headers:{Accept:"application/json"},cf:{cacheTtl:0}});
 if(!response.ok)throw Error("HOURLY_ACTION_SOURCE_UNAVAILABLE");
 const raw=await response.text();
 if(raw.length>8000000)throw Error("HOURLY_ACTION_SOURCE_TOO_LARGE");
 return validateHourly(JSON.parse(raw)).find(item=>item.id===id)||null;
}

export async function newsMasterTable(db){
 if(!db)throw Error("MASTER_NEWS_STORAGE_UNAVAILABLE");
 if(masterTableReady)return;
 await db.prepare("CREATE TABLE IF NOT EXISTS news_master_flags (event_id TEXT PRIMARY KEY,suppressed_at TEXT,published_at TEXT,marked_red INTEGER NOT NULL DEFAULT 0)").run();
 // The counter is refreshed on both V2 tabs: bound the scan to 24 hours.
 await db.prepare("CREATE INDEX IF NOT EXISTS idx_news_master_flags_published_at ON news_master_flags(published_at DESC)").run();
 masterTableReady=true;
}

export function projectMaster(master,flags,params=new URLSearchParams(),{orders=[],privateView=false,controlsEnabled=false}={}){
 const states=new Map(flags.map(x=>[x.event_id,x]));
 const q=(params.get("q")||"").trim().toLocaleLowerCase("es").slice(0,120);
 const visible=controlsEnabled?bolOrderProjection(master.items,orders):master.items;
 const allItems=visible.filter(row=>!states.get(row.id)?.suppressed_at).map(row=>({
  ...row,published_at:states.get(row.id)?.published_at||null,
  marked_red:states.get(row.id)?.marked_red===1
 })).map(row=>{if(privateView)return row;const {bol_order,...publicRow}=row;return publicRow;});
 // The badge spans the entire current master, never just the visible page or
 // a search result. Both the badge and pagination use the arrival order.
 const newestFirst=allItems.slice().sort(newestArrivalFirst);
 const latestRed=newestFirst.findIndex(item=>item.marked_red);
 const unmarked_since_last_red=latestRed<0?newestFirst.length:latestRed;
 // Apply R filter before pagination, only on the authenticated list.
 const withoutR=privateView&&params.get("without_r")==="1";
 const items=newestFirst.filter(row=>(!withoutR||!row.marked_red)&&(!q||`${row.title} ${row.sources.map(s=>s.source).join(" ")}`.toLocaleLowerCase("es").includes(q)));
 const pageRaw=Number(params.get("page")||"1");
 const pages=Math.max(1,Math.ceil(items.length/40));
 const focusId=privateView?params.get("focus_id"):null;
 const focusAt=privateView?params.get("focus_at"):null;
 const focusIndex=focusId&&ID.test(focusId)?items.findIndex(row=>row.id===focusId&&row.verified_at===focusAt):-1;
 const page=focusIndex>=0?Math.floor(focusIndex/40)+1:Math.min(pages,Number.isSafeInteger(pageRaw)&&pageRaw>0?pageRaw:1);
 let pageItems=items.slice((page-1)*40,page*40);
 const extra=privateView?{bol_controls_enabled:controlsEnabled}:{};
 if(privateView&&focusId)extra.related_focus_found=focusIndex>=0;
 if(privateView&&params.get("related")==="1"){
  try{pageItems=relatePage(newestFirst,pageItems);extra.related_state="READY";}
  catch{extra.related_state="UNAVAILABLE";}
  extra.related_verified_same_event=false;
 }
 const {radar_coverage,...publicMaster}=master;
 if(privateView)extra.radar_health=radarCoverageStatus(radar_coverage,master.observed_at);
 return {...publicMaster,total:items.length,pages,page,unmarked_since_last_red,items:pageItems,...extra};
}


 // The authoritative flags table is unchanged. The v2 snapshot is keyed
 // by 'k'||hex(event_id) so SQLite JSON paths cannot be affected by punctuation.
 // Keep v1 tables/triggers intact: an older Worker can still roll back safely.
 // New triggers patch only the cached row atomically with the source write.
 const newsFlagsReady=new WeakMap();
 const FLAGS_SNAPSHOT="news_master_flags_snapshot_v2";
 const FLAGS_TABLE_SQL="CREATE TABLE IF NOT EXISTS "+FLAGS_SNAPSHOT+" (id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT NOT NULL,cached_at_ms INTEGER NOT NULL)";
 const flagJson=(prefix="")=>"json_object('event_id',"+prefix+"event_id,'suppressed_at',"+prefix+"suppressed_at,'published_at',"+prefix+"published_at,'marked_red',"+prefix+"marked_red)";
 const flagPath=prefix=>"'$.k'||hex("+prefix+"event_id)";
 // Reject a damaged/oversized cache rather than risking a failed authoritative
 // write. No timestamp extension: the normal periodic full reconciliation stays.
 // Bound the old payload plus the whole incoming row below D1's row-size limit.
 const cacheGuard=extra=>"DELETE FROM "+FLAGS_SNAPSHOT+" WHERE id=1 AND NOT (CASE WHEN json_valid(payload) THEN json_type(payload)='object' AND length(CAST(payload AS BLOB))+"+extra+"<=1500000 ELSE 0 END); ";
 const newSize="length(CAST("+flagJson("NEW.")+" AS BLOB))+2*length(CAST(NEW.event_id AS BLOB))+16";
 const patchNew=base=>"UPDATE "+FLAGS_SNAPSHOT+" SET payload=json_set("+base+","+flagPath("NEW.")+","+flagJson("NEW.")+") WHERE id=1;";
 const FLAGS_TRIGGERS=[
  "CREATE TRIGGER IF NOT EXISTS "+FLAGS_SNAPSHOT+"_insert AFTER INSERT ON news_master_flags BEGIN "+cacheGuard(newSize)+patchNew("payload")+" END",
  "CREATE TRIGGER IF NOT EXISTS "+FLAGS_SNAPSHOT+"_update AFTER UPDATE ON news_master_flags WHEN OLD.event_id IS NOT NEW.event_id OR OLD.suppressed_at IS NOT NEW.suppressed_at OR OLD.published_at IS NOT NEW.published_at OR OLD.marked_red IS NOT NEW.marked_red BEGIN "+cacheGuard(newSize)+patchNew("json_remove(payload,"+flagPath("OLD.")+")")+" END",
  "CREATE TRIGGER IF NOT EXISTS "+FLAGS_SNAPSHOT+"_delete AFTER DELETE ON news_master_flags BEGIN "+cacheGuard("0")+"UPDATE "+FLAGS_SNAPSHOT+" SET payload=json_remove(payload,"+flagPath("OLD.")+") WHERE id=1; END"
 ];
 const FLAGS_READ="SELECT payload FROM "+FLAGS_SNAPSHOT+" WHERE id=1 AND cached_at_ms>? AND cached_at_ms<=?";
 const FLAGS_FILL="INSERT INTO "+FLAGS_SNAPSHOT+"(id,payload,cached_at_ms) SELECT 1,(SELECT COALESCE(json_group_object('k'||hex(event_id),"+flagJson()+"),'{}') FROM news_master_flags),? WHERE NOT EXISTS (SELECT 1 FROM "+FLAGS_SNAPSHOT+" WHERE id=1 AND cached_at_ms>? AND cached_at_ms<=?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,cached_at_ms=excluded.cached_at_ms";
 const FLAGS_DIRECT="SELECT event_id,suppressed_at,published_at,marked_red FROM news_master_flags";
 async function ensureNewsFlagsSnapshot(db){
  let pending=newsFlagsReady.get(db);
  if(!pending){
   pending=(async()=>{
    // DDL is atomic; a partial setup must never authorize a cached read.
    await db.batch([FLAGS_TABLE_SQL,...FLAGS_TRIGGERS].map(sql=>db.prepare(sql)));
   })();
   newsFlagsReady.set(db,pending);
   pending.catch(()=>{if(newsFlagsReady.get(db)===pending)newsFlagsReady.delete(db);});
  }
  await pending;
 }
 function decodeNewsFlags(row){
  if(typeof row?.payload!=="string")throw Error("NEWS_FLAGS_SNAPSHOT_INVALID");
  const decoded=JSON.parse(row.payload);
  if(!decoded||typeof decoded!=="object"||Array.isArray(decoded))throw Error("NEWS_FLAGS_SNAPSHOT_INVALID");
  const values=Object.values(decoded);
  if(values.some(x=>!x||typeof x.event_id!=="string"||![0,1].includes(x.marked_red)||!(x.suppressed_at===null||typeof x.suppressed_at==="string")||!(x.published_at===null||typeof x.published_at==="string")))throw Error("NEWS_FLAGS_SNAPSHOT_INVALID");
  return values;
 }
 export async function readNewsFlags(db,clock=Date.now){
  try{
   await ensureNewsFlagsSnapshot(db);
   const now=clock(),cutoff=now-900000;
   const hit=await db.prepare(FLAGS_READ).bind(cutoff,now).first();
   if(hit)return decodeNewsFlags(hit);
   // Recheck, build and read in ONE database transaction. Concurrent requests
   // cannot overwrite a more recent invalidation with old flags.
   const result=await db.batch([
    db.prepare(FLAGS_FILL).bind(now,cutoff,now),
    db.prepare(FLAGS_READ).bind(cutoff,now)
   ]);
   return decodeNewsFlags(result[1]?.results?.[0]);
  }catch{
   // Unsupported DDL, oversized cache, malformed payload or transient error:
   // direct authoritative read, never an old snapshot or empty synthetic list.
   return (await db.prepare(FLAGS_DIRECT).all()).results||[];
  }
 }

export async function readNewsMaster(env,params=new URLSearchParams(),{fetcher=fetch,privateView=false}={}){
 const [master]=await Promise.all([fetchCombined(fetcher),newsMasterTable(env.MARKS_DB)]);
 const flags=await readNewsFlags(env.MARKS_DB);
 const enabled=evolutionEnabled(env);
 const orders=enabled?await readBolOrders(env.MARKS_DB):[];
 const view=projectMaster(master,flags,params,{orders,privateView,controlsEnabled:enabled});
 if(privateView&&radarInvEnabled(env)){
  try{view.items=await attachRadarInv(env.MARKS_DB,view.items);view.radar_inv_enabled=true;}
  catch{view.radar_inv_enabled=false;view.radar_inv_unavailable=true;}
 }
 return view;
}

export async function actOnMaster(request,env,{json,sameOrigin}){
 if(request.method!=="POST"||!sameOrigin(request))return json({error:"method_not_allowed"},405);
 if(Number(request.headers.get("content-length")||0)>2000)return json({error:"invalid_payload"},413);
 let body;try{body=await request.json();}catch{return json({error:"invalid_payload"},400);}
 const id=body?.id,action=body?.action;
 const isBolOrder=["rewrite","defer"].includes(action);
 if(!ID.test(id||"")||(!["suppress","published","red"].includes(action)&&!(isBolOrder&&evolutionEnabled(env)))||
    (action==="red"&&typeof body.value!=="boolean"))return json({error:"invalid_payload"},400);
 try{
  if(isBolOrder){
   const row=await currentBolArticle(id);
   if(!row)return json({error:"news_not_current"},409);
   await newsMasterTable(env.MARKS_DB);
   const saved=await queueBolOrder(env.MARKS_DB,row,action,body.verified_at);
   if(!saved.ok)return json({error:saved.error},409);
   return json({ok:true,id,action,order_id:saved.order.order_id,state:"queued",publication_sent:false},202);
  }
  // The normal combined read may omit BOL temporarily because it uses a
  // cached GitHub response and intentionally tolerates an unavailable BOL
  // source. Verify the exact current BOL identity before returning 409.
  let present=false;
  try{present=(await fetchCombined()).items.some(item=>item.id===id);}catch{}
  if(!present){
   try{present=await verifyCurrentBOLId(id);}catch{
    return json({error:"news_identity_verification_unavailable"},503);
   }
   if(!present)return json({error:"news_not_current"},409);
  }
  await newsMasterTable(env.MARKS_DB);
  const previous=await env.MARKS_DB.prepare("SELECT suppressed_at,published_at,marked_red FROM news_master_flags WHERE event_id=?").bind(id).first();
  if(previous?.suppressed_at)return json({error:"news_suppressed"},409);
  if(action==="red"){
   const chosen=body.value?1:0;
   // An identical R request is already satisfied. The authoritative read is
   // its linearization point; no write, no trigger, no cache invalidation.
   if(previous?.marked_red===chosen)return json({ok:true,id,action,marked_red:chosen===1});
   const changed=await env.MARKS_DB.prepare(
    "INSERT INTO news_master_flags(event_id,marked_red) VALUES(?,?) ON CONFLICT(event_id) DO UPDATE SET marked_red=excluded.marked_red WHERE news_master_flags.suppressed_at IS NULL RETURNING marked_red"
   ).bind(id,chosen).first();
   if(!changed)return json({error:"news_changed"},409);
   return json({ok:true,id,action,marked_red:changed.marked_red===1});
  }
  if(action==="published"&&previous?.published_at){
   // A previously registered publication must also be visibly red.
   await env.MARKS_DB.prepare("UPDATE news_master_flags SET marked_red=1 WHERE event_id=? AND suppressed_at IS NULL AND marked_red<>1").bind(id).run();
   return json({ok:true,replay:true,id,published_at:previous.published_at,marked_red:true});
  }
  if(action==="suppress"&&previous?.published_at)return json({error:"news_already_published"},409);
  const stamp=new Date().toISOString();
  // One atomic conditional upsert; concurrent tabs cannot erase each other's state.
  const column=action==="suppress"?"suppressed_at":"published_at";
  const redInsert=action==="published"?",marked_red":"";
  const redValue=action==="published"?",1":"";
  const redUpdate=action==="published"?",marked_red=1":"";
  const row=await env.MARKS_DB.prepare(
   `INSERT INTO news_master_flags(event_id,${column}${redInsert}) VALUES(?,?${redValue}) ON CONFLICT(event_id) DO UPDATE SET ${column}=excluded.${column}${redUpdate} WHERE news_master_flags.suppressed_at IS NULL AND news_master_flags.published_at IS NULL RETURNING event_id,${column} AS action_at`
  ).bind(id,stamp).first();
  if(!row)return json({error:"news_changed"},409);
  return json({ok:true,id,action,at:row.action_at,marked_red:action==="published",publication_sent:false});
 }catch{return json({error:"news_master_action_unavailable"},503);}
}

export async function newsMasterPublicationCount(env,{json}){
 try{
  await newsMasterTable(env.MARKS_DB);
  const since=new Date(Date.now()-DAY).toISOString(),until=new Date().toISOString();
  const master=await env.MARKS_DB.prepare("SELECT event_id,published_at FROM news_master_flags WHERE published_at>? AND published_at<=? ORDER BY published_at DESC").bind(since,until).all();
  const events=(master.results||[]).map(r=>({event_id:r.event_id,pressed_at_ms:Date.parse(r.published_at)}));
  // Include publications recorded in the outgoing pre-migration workflow.
  const hasOld=await env.MARKS_DB.prepare("SELECT name FROM sqlite_master WHERE type='table' AND name='news_actions'").first();
  if(hasOld){
   const old=await env.MARKS_DB.prepare("SELECT event_id,created_at FROM news_actions WHERE created_at>? AND created_at<=? AND json_extract(body,'$.action') IN ('publish','publication') ORDER BY created_at DESC LIMIT 200").bind(since,until).all();
   const seen=new Set(events.map(x=>x.event_id));
   for(const r of old.results||[]){if(!seen.has(r.event_id)&&ID.test(r.event_id)){events.push({event_id:r.event_id,pressed_at_ms:Date.parse(r.created_at)});seen.add(r.event_id);}}
  }
  events.sort((a,b)=>b.pressed_at_ms-a.pressed_at_ms);
  return json({count:events.length,limit:PUBLICATION_LIMIT,window_hours:24,events});
 }catch{return json({error:"news_publication_counter_unavailable"},503);}
}
