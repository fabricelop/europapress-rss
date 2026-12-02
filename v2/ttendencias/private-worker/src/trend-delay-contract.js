// Pure DELAY transition contract; persistence/scheduler must implement the
// returned transition and enqueue atomically. Never mutate the old editorial.
const ID=/^trv2-[a-f0-9]{24}$/;
const stamp=v=>typeof v==="string"&&Number.isFinite(Date.parse(v));
export const DELAY_EDITORIAL_HINT="Actualización diferida: verifica primero los hechos nuevos posteriores a la explicación anterior; consulta fuentes fiables y primarias actuales. Comprueba si el partido, sorteo, decisión o evento ya terminó; incluye el resultado oficial solo si está confirmado. Si continúa, distingue lo provisional de lo definitivo. No reutilices sin contrastar ni inventes novedades.";
function exact(a,b){
 return !!a&&!!b&&ID.test(a.trend_id||"")&&a.trend_id===b.trend_id&&Number.isSafeInteger(a.revision)&&a.revision>=1&&a.revision===b.revision&&stamp(a.entered_top30_at)&&a.entered_top30_at===b.entered_top30_at;
}
export function delayBlocks(delay,item){
 return delay?.state==="DELAYED"&&exact(delay,item);
}
export function transitionDelay({delay=null,item,action,until,now,marked=false,inProgress=false}){
 if(!exact(item,item)||!Number.isFinite(now))return {state:"INVALID_IDENTITY"};
 if(action==="set"){
  if(marked)return {state:"MARKED_R"};
  if(inProgress)return {state:"IN_PROGRESS"};
  if(!stamp(until)||Date.parse(until)<=now)return {state:"INVALID_TIME"};
  return {state:"DELAYED",delay:{trend_id:item.trend_id,revision:item.revision,entered_top30_at:item.entered_top30_at,until:new Date(Date.parse(until)).toISOString(),state:"DELAYED"},enqueue:false};
 }
 if(!delayBlocks(delay,item))return {state:"NO_CURRENT_DELAY",enqueue:false};
 if(action==="cancel"||action==="mark"||action==="left_top30"||marked)return {state:"CANCELLED",delay:null,enqueue:false};
 if(action==="tick"&&now<Date.parse(delay.until))return {state:"DELAYED",delay,enqueue:false};
 if(action==="finish"||action==="tick"){
  if(inProgress)return {state:"DELAYED",delay,enqueue:false};
  return {state:"DUE",delay,enqueue:true,request:{trend_id:item.trend_id,base_revision:item.revision,entered_top30_at:item.entered_top30_at,mode:"delay_refresh",hints:DELAY_EDITORIAL_HINT,preserve_previous:true}};
 }
 return {state:"INVALID_ACTION",enqueue:false};
}
