// Pure contract shared by the private Radar INV queue, UI projection and tests.
// No I/O, publication, BOL order or radar admission effects.
const ID=/^ttn2-[a-f0-9]{24}$/;
const UUID=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
const DATE=v=>typeof v==="string"&&Number.isFinite(Date.parse(v));
const str=(v,min,max)=>typeof v==="string"&&v.trim()===v&&v.length>=min&&v.length<=max&&!/[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(v);
function canonical(u){
 if(typeof u!=="string"||u.length>1500)return null;
 try{const x=new URL(u);if(x.protocol!=="https:"||x.username||x.password||x.port||x.hash||!x.hostname.includes(".")||/^(?:\d|localhost\b)/i.test(x.hostname)||x.hostname.endsWith(".local")||x.hostname.endsWith(".internal"))return null;
 const h=x.hostname.toLowerCase().replace(/^www\./,""),p=h.split(".");
 const domain=p.slice(-2).join(".");
 const family=["co.uk","com.au","com.es","co.jp","com.br","com.mx"].includes(domain)?p.slice(-3).join("."):domain;
 return {url:x.href,family};}catch{return null;}
}
export function radarInvIdentity(row){
 if(!row||!ID.test(row.id||"")||row.origin==="trend_hourly"||!DATE(row.verified_at)||!str(row.title,1,500)||!Array.isArray(row.sources)||row.sources.length<4)return null;
 return {event_id:row.id,base_verified_at:row.verified_at};
}
export function validInvOrder(order){
 return !!order&&ID.test(order.event_id||"")&&UUID.test(order.request_id||"")&&DATE(order.base_verified_at)&&DATE(order.requested_at)&&["QUEUED","RUNNING","PERSISTED","FAILED","EXPIRED"].includes(order.state);
}
export function validateInvResult(value,order){
 if(!validInvOrder(order)||!value||Object.keys(value).sort().join(",")!=="base_verified_at,body,event_id,request_id,source_evidence,summary,title,x_text"||
 value.event_id!==order.event_id||value.request_id!==order.request_id||value.base_verified_at!==order.base_verified_at||
 !str(value.title,15,200)||!str(value.summary,40,350)||!str(value.body,300,4500)||!str(value.x_text,25,256)||
 !Array.isArray(value.source_evidence)||value.source_evidence.length<2||value.source_evidence.length>8)return null;
 const domains=new Set(),urls=new Set(),sources=[];
 for(const s of value.source_evidence){
  if(!s||Object.keys(s).sort().join(",")!=="publisher,supports,title,url"||!str(s.publisher,2,100)||!str(s.title,5,500)||!str(s.supports,10,500))return null;
  const u=canonical(s.url);if(!u||urls.has(u.url))return null;
  urls.add(u.url);domains.add(u.family);sources.push({...s,url:u.url});
 }
 if(domains.size<2)return null;
 return {...value,source_evidence:sources};
}
export function projectRadarInv(row,stored){
 const identity=radarInvIdentity(row);
 if(!identity||!validInvOrder(stored)||stored.event_id!==row.id)return row;
 let result=null;
 if(stored.result){
  try{const v=JSON.parse(stored.result);
   result=validateInvResult(v,{...stored,request_id:v.request_id,base_verified_at:v.base_verified_at});
  }catch{}
 }
 return {...row,radar_inv:{state:stored.base_verified_at===identity.base_verified_at?stored.state:"STALE",
  requested_at:stored.requested_at,updated_at:stored.result_at||null,
  result:result?{title:result.title,summary:result.summary,body:result.body,x_text:result.x_text,source_evidence:result.source_evidence,stale:result.base_verified_at!==identity.base_verified_at}:null}};
}
