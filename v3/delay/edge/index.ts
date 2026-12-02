const base="https://gafyvotjwnzwspacnfap.supabase.co",origin="https://ttactualidad-v3.rainyraven22.chatgpt.site";
const anon=Deno.env.get("SUPABASE_ANON_KEY"),service=Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
const uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
function cors(o){return o===origin?{"Access-Control-Allow-Origin":o,"Access-Control-Allow-Methods":"POST, OPTIONS","Access-Control-Allow-Headers":"authorization, apikey, content-type","Vary":"Origin"}:{}}
function reply(status,data,o){return Response.json(data,{status,headers:{"Cache-Control":"no-store","X-Content-Type-Options":"nosniff",...cors(o)}})}
async function bounded(req){if(!req.body)throw Error("missing_body");const rd=req.body.getReader();let n=0,s="";const dec=new TextDecoder("utf-8",{fatal:true});try{for(;;){const {done,value}=await rd.read();if(done)break;n+=value.byteLength;if(n>4096){await rd.cancel();throw Error("body_limit")}s+=dec.decode(value,{stream:true})}s+=dec.decode();return JSON.parse(s)}finally{rd.releaseLock()}}
async function rpc(name,args){const r=await fetch(base+"/rest/v1/rpc/"+name,{method:"POST",headers:{apikey:service,Authorization:"Bearer "+service,"Content-Type":"application/json"},body:JSON.stringify(args),redirect:"manual",signal:AbortSignal.timeout(10000)});if(r.status>=300&&r.status<400||!r.ok)throw Error("rpc_unavailable");return await r.json()}
Deno.serve(async req=>{
 const o=req.headers.get("Origin");if(o!==origin)return reply(403,{ok:false,error:"origin_refused"},null);
 if(req.method==="OPTIONS")return new Response(null,{status:204,headers:cors(o)});
 if(req.method!=="POST")return reply(405,{ok:false,error:"post_required"},o);
 if(!anon||!service||anon===service)return reply(503,{ok:false,error:"not_configured"},o);
 const token=req.headers.get("Authorization");if(!token||!/^Bearer [A-Za-z0-9_.-]{20,8192}$/.test(token))return reply(401,{ok:false,error:"authentication_required"},o);
 try{
  const u=await fetch(base+"/auth/v1/user",{headers:{apikey:anon,Authorization:token},redirect:"manual",signal:AbortSignal.timeout(8000)});
  if(u.status>=300&&u.status<400||!u.ok)return reply(401,{ok:false,error:"invalid_session"},o);
  const user=await u.json();if(!uuid.test(user.id||"")||user.role!=="authenticated"||user.is_anonymous===true||await rpc("ttv2_bench_is_allowed",{p_user_id:user.id})!==true)return reply(403,{ok:false,error:"user_not_allowed"},o);
  if(req.headers.get("Content-Type")?.split(";")[0].trim()!=="application/json"||Number(req.headers.get("Content-Length")||0)>4096)return reply(415,{ok:false,error:"json_required"},o);
  let b;try{b=await bounded(req)}catch{return reply(400,{ok:false,error:"invalid_body"},o)}
  if(!b||typeof b!=="object"||Array.isArray(b))return reply(400,{ok:false,error:"invalid_request"},o);
  const op=b.op;
  let args={};
  if(op==="list"&&Object.keys(b).length===1){}
  else if(["set","cancel","finish"].includes(op)){
   const last=op==="set"?"until":"request_id";
   const expected=["op","trend_id","identity","revision","entered_top30_at",last].sort().join(",");
   if(Object.keys(b).sort().join(",")!==expected||typeof b.trend_id!=="string"||!/^trv2-[a-f0-9]{24}$/.test(b.trend_id)||typeof b.identity!=="string"||!(/^[a-f0-9]{64}$/).test(b.identity)||!Number.isSafeInteger(b.revision)||b.revision<1||b.revision>999999||!isStamp(b.entered_top30_at)||(op==="set"?!isStamp(b.until):typeof b.request_id!=="string"||!uuid.test(b.request_id)))return reply(400,{ok:false,error:"invalid_identity"},o);
   const {op:_,...rest}=b;args=rest;
  }else return reply(400,{ok:false,error:"invalid_request"},o);
  const result=await rpc("ttv3_delay",{p_user_id:user.id,p_op:op,p_args:args});
  if(!result||typeof result.state!=="string")throw Error("invalid_rpc_result");
  const success=["READY","DISABLED","WAITING","CANCELLED","REFRESHING"].includes(result.state);
  return reply(success?200:409,{ok:success,result},o);
 }catch{return reply(503,{ok:false,error:"delay_service_unavailable"},o)}
});
function isStamp(s){return typeof s==="string"&&s.length<=64&&/^\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d(?::?\d\d)?)$/.test(s)&&Number.isFinite(Date.parse(s))}
