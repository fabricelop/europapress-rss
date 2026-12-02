import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {fileURLToPath} from "node:url";
import {dirname,join} from "node:path";

const base=join(dirname(fileURLToPath(import.meta.url)),"..");
const app=readFileSync(join(base,"web-source/app.js"),"utf8");
const built=readFileSync(join(base,"dist/app.js"),"utf8");
const index=readFileSync(join(base,"dist/index.html"),"utf8");
const css=readFileSync(join(base,"dist/styles.css"),"utf8");

const start=app.indexOf("function movementIndicator(item)");
const end=app.indexOf("\nfunction top30Since(item)",start);
assert.ok(start>=0&&end>start,"movement indicator is present in the private source");
const el=(tag,cls,value)=>({tag,className:cls,textContent:String(value),title:"",setAttribute(key,val){this[key]=val}});
const move=new Function("el",app.slice(start,end)+"\nreturn movementIndicator;")(el);

test("each private Top 30 rank displays the real previous-snapshot position delta",()=>{
 const up=move({rank:1,previous_rank:5,movement:"up"});
 assert.equal(up.textContent,"↑ 4");
 assert.match(up.className,/up/);
 const down=move({rank:8,previous_rank:5,movement:"down"});
 assert.equal(down.textContent,"↓ 3");
 assert.match(down.className,/down/);
 const same=move({rank:3,previous_rank:3,movement:"unchanged"});
 assert.equal(same.textContent,"—");
 assert.match(same.className,/same/);
 assert.equal(move({rank:1,previous_rank:null,movement:"entry"}).textContent,"Nueva");
 assert.equal(move({rank:1,previous_rank:null,movement:"short_return"}).textContent,"Vuelve");
 assert.equal(move({rank:1,previous_rank:null,movement:"reentry"}).textContent,"Vuelve");
 assert.equal(move({rank:1,previous_rank:null,movement:"baseline"}).textContent,"—");
});

test("private site shows entry date, explanation date, and full radar date",()=>{
 const since=app.indexOf("function top30Since(item)");
 const tail=app.indexOf("\nfunction render()",since);
 assert.ok(since>=0&&tail>since);
 assert.match(app.slice(since,tail),/entered_top30_at/);
 assert.match(app,/title\.append\(entered\)/);
 assert.match(app,/title\.append\(time\)/);
 assert.match(built,/function movementIndicator\(item\)/);
 assert.match(built,/function top30Since\(item\)/);
 assert.match(built,/updateRadar\(state\.captured\)/);
 assert.match(built,/weekday:"short"/);
 assert.match(css,/\.movement-indicator\.up/);
 assert.match(css,/\.movement-indicator\.down/);
 assert.match(css,/\.movement-indicator\.return/);
 assert.match(app,/Regresó al Top 30 el:/);
 assert.match(index,/styles\.css/);
});

test("date labels distinguish current Top 30 entry from editorial capture and age is advisory",()=>{
 const from=app.indexOf("function spanishStamp(value)");
 const to=app.indexOf("\nfunction movementIndicator(item)",from);
 assert.ok(from>=0&&to>from);
 const {top30Since,explanationTime,explanationAgeIndicator}=new Function("el",app.slice(from,to)+
  "\n"+app.slice(app.indexOf("function top30Since(item)"),app.indexOf("\nfunction attachGeneratedImage(",app.indexOf("function top30Since(item)")))+
  "\nreturn {top30Since,explanationTime,explanationAgeIndicator};")(el);
 const inAt="2026-11-19T18:16:00Z",earlier="2026-11-18T21:40:00Z";
 const item={status:"explicada",entered_top30_at:inAt,captured_at:earlier,movement:"entry"};
 assert.match(top30Since(item).textContent,/En el Top 30 desde: 19\/11.*19:16/);
 assert.match(explanationTime(item).textContent,/Explicada el: 18\/11.*22:40/);
 const review=explanationAgeIndicator(item);
 assert.equal(review.textContent,"REVISAR");
 assert.match(review.className,/age-review/);
 assert.match(review.title,/Valora REI-T/);
 const old=explanationAgeIndicator({...item,captured_at:"2026-11-17T17:00:00Z"});
 assert.equal(old.textContent,"ANTIGUA");
 assert.match(old.className,/age-old/);
 const valid=explanationAgeIndicator({...item,captured_at:"2026-11-19T19:00:00Z"});
 assert.equal(valid.textContent,"VIGENTE");
 assert.match(valid.className,/age-current/);
 assert.equal(explanationAgeIndicator({...item,status:"pendiente"}),null);
 assert.equal(explanationAgeIndicator({...item,entered_top30_at:"invalid"}),null);
 assert.match(top30Since({...item,movement:"reentry"}).textContent,/Regresó al Top 30 el:/);
 assert.match(app,/const age=reset\?null:explanationAgeIndicator\(item\)/);
 assert.match(css,/\.age-review/);
 assert.match(css,/\.age-old/);
 assert.match(built,/function explanationAgeIndicator\(item\)/);
});
test("a re-explained trend shows both the previous and current explanation dates",()=>{
 const begin=app.indexOf("function spanishStamp(value)");
 const end=app.indexOf("\nfunction explanationAgeIndicator(item)",begin);
 const {previousExplanationTime,explanationTime}=new Function("el",app.slice(begin,end)+
  "\nreturn {previousExplanationTime,explanationTime};")(el);
 const row={status:"explicada",captured_at:"2026-11-22T07:20:00Z",
  previous_explained_at:"2026-11-15T09:10:00Z"};
 assert.match(previousExplanationTime(row).textContent,/Explicación anterior: 15\/11.*10:10/);
 assert.match(explanationTime(row).textContent,/Explicada el: 22\/11.*08:20/);
 assert.equal(previousExplanationTime({...row,previous_explained_at:""}),null);
 assert.match(app,/if\(previousTime\)title\.append\(previousTime\)/);
 assert.match(built,/function previousExplanationTime\(item\)/);
 assert.match(app,/Reelaboración automática · explicación anterior de más de 48 horas/);
});
test("private app only loads state through its authorized Worker proxy",()=>{
 assert.match(built,/const BASE="\/api\/state\/"/);
 assert.doesNotMatch(built,/const BASE="https:\/\/raw\.githubusercontent\.com/);
 assert.doesNotMatch(built,/localStorage\.setItem\(MARKS_KEY/);
 assert.match(built,/\/api\/marks/);
});

test("R remains clickable in collapsed card without toggling its disclosure",()=>{
 const r=app.indexOf('const flag=el("button","red-toggle","R");');
 const end=app.indexOf('const body=el("div","explanation"',r);
 assert.ok(r>=0&&end>r,"R control is part of every Top30 item");
 const block=app.slice(r,end);
 assert.match(block,/event\.preventDefault\(\)/);
 assert.match(block,/event\.stopPropagation\(\)/);
 assert.match(block,/actionRow\.append\(flag\)/);
 assert.doesNotMatch(block,/card\.append\(flag\)/);
 assert.match(css,/\.trend\.marked-red\{background:/);
 assert.match(css,/\.red-toggle\{position:static;flex:none/);
 assert.match(built,/actionRow\.append\(flag\)/);
 assert.match(built,/controls\.append\(statusRow,actionRow,imageRow\)/);
 assert.match(built,/head\.append\(el\("span","rank","T"\+item\.rank\),title,controls\)/);
});

test("REI-T hides old revision except the explicit DELAY preservation path",()=>{
 assert.match(app,/function reResetPending\(item\)/);
 assert.match(app,/const reset=!delayed&&reResetPending\(item\)&&!prior/);
 assert.match(app,/REI-T solicitada · reinicio pendiente/);
 assert.match(app,/En revisión · nueva explicación en preparación/);
 assert.match(app,/const time=reset\?null:explanationTime\(item\)/);
 assert.match(app,/if\(!reset&&\(imageReady\(item\)\|\|item\.image_suppressed===true\)\)/);
 assert.match(app,/if\(!delayed&&\(!reset\|\|item\.status!==\"explicada\"\)\)makePublishButtons\(card,item\)/);
 assert.match(app,/if\(!reset\)attachGeneratedImage\(card,item\)/);
 assert.match(css,/\.review-state/);
});

test("successful REI-T clears only its red mark in both normal and incident cards",()=>{
 const normal=app.slice(app.indexOf("function appendEditorialReButtons(editing,item){"),
  app.indexOf("\nfunction makePublishButtons(",app.indexOf("function appendEditorialReButtons(editing,item){")));
 const incident=app.slice(app.indexOf('if(item.status==="incidencia"){'),
  app.indexOf('if(item.status==="pendiente"||item.status==="en_elaboracion"){'));
 for(const block of [normal,incident]){
  assert.match(block,/if\(!response\.ok\)throw Error/);
  assert.match(block,/result\.queued!==true\|\|result\.marked_red!==false/);
  assert.match(block,/state\.reRequests\.push\(/);
  assert.match(block,/delete redMarks\[item\.trend_id\]/);
  assert.match(block,/Marca roja retirada/);
  assert.match(block,/render\(\)/);
 }
 assert.match(built,/delete redMarks\[item\.trend_id\]/);
 assert.match(app,/root\.append\(card\);\s*}\s*updateTopicIcons\(\);\s*updateTop30WithoutRCounter\(\)/);
});

test("REI-T is distinct from RE-X and a diagnostic is visible without leaking logs",()=>{
 assert.match(app,/"publish-action re-explain-action","REI-T"/);
 assert.match(app,/"publish-action re-x-action","RE-X"/);
 assert.match(app,/"editorial-failure-flag"/);
 assert.match(app,/"editorial-failure-detail"/);
 assert.match(css,/\.editorial-failure-flag/);
});
test("REI-IA appears only on explained image incidents and never requests a new editorial revision",()=>{
 const start=app.indexOf("function appendEditorialReButtons(editing,item){"),end=app.indexOf("\nfunction makePublishButtons(",start);
 assert.ok(start>=0&&end>start);
 const block=app.slice(start,end);
 assert.match(block,/item\.status==="explicada"&&item\.image_incident_available===true/);
 assert.match(block,/item\.image_in_progress!==true&&!imageReady\(item\)/);
 assert.match(block,/"publish-action re-image-action","REI-IA"/);
 assert.match(block,/fetch\("\/api\/trend-image-retry",\{method:"POST"/);
 assert.match(block,/JSON\.stringify\(\{trend_id:item\.trend_id,revision:item\.revision,\.\.\.extra\}\)/);
 assert.match(block,/let response=await requestRetry\(\{\}\)/);
 assert.match(block,/detail\?\.error==="image_login_recovery_required"/);
 assert.match(block,/window\.confirm\("¿Has vuelto a iniciar sesión/);
 assert.match(block,/requestRetry\(\{login_recovered:true,incident_at:detail\.incident_at\}\)/);
 assert.match(block,/la explicación no cambia/);
 assert.match(built,/"REI-IA"/);
 assert.match(css,/\.re-image-action\{/);
 assert.doesNotMatch(block,/"publish-action re-explain-action","REI"/);
});

test("REI-IA replaces I with a durable waiting icon even on old Windows projections",()=>{
 const from=app.indexOf("function imageRetryRequested(item){"),to=app.indexOf("\nfunction ",from+10);
 assert.ok(from>=0&&to>from);
 const state={imageRetryRequests:[{trend_id:"trv2-"+"a".repeat(24),revision:2,
   incident_at:"2026-11-20T22:04:21Z",requested_at:new Date().toISOString()}]};
 const requested=new Function("state",app.slice(from,to)+";return imageRetryRequested;")(state);
 const item={trend_id:state.imageRetryRequests[0].trend_id,revision:2,image_incident_available:true};
 assert.equal(requested(item),true,"missing image_incident_at must not hide a saved request");
 assert.equal(requested({...item,revision:3}),false);
 assert.equal(requested({...item,trend_id:"trv2-"+"c".repeat(24)}),false);
 state.imageRetryRequests[0].requested_at=new Date(Date.now()-4*3600000).toISOString();
 assert.equal(requested(item),false,"outdated requests show a new incident instead");
 assert.match(app,/const imagePending=!reset&&!imageReady\(item\)&&imageRetryRequested\(item\)/);
 assert.match(app,/if\(!reset&&!imagePending&&!imageReady\(item\)/);
 assert.match(app,/"image-working-icon image-queued-icon","◷"/);
 assert.match(css,/\.image-queued-icon\{/);
});

test("sticky Radar and PU header includes rolling 24-hour manual click history",()=>{
 assert.match(index,/id="top-bar"/);
 assert.match(index,/id="radar-time"/);
 assert.match(index,/id="publication-summary"/);
 assert.match(index,/id="publication-history"/);
 assert.match(css,/\.top-bar\{position:sticky;top:env\(safe-area-inset-top\)/);
 assert.match(css,/body\{min-height:100dvh;padding-top:env\(safe-area-inset-top\)\}/);
 assert.match(css,/main\{width:100%;padding:0 0 env\(safe-area-inset-bottom\)\}/);
 assert.doesNotMatch(css,/main\{[^}]*padding:env\(safe-area-inset-top\)/);
 assert.match(built,/function loadPublications\(\)/);
 assert.match(built,/dateStyle:"short",timeStyle:"medium"/);
 assert.match(built,/\/api\/publication-count/);
 assert.match(built,/const pu=el\("button","publish-action publication-mark-action","PU"\)/);
});

test("trend detail says whether automatic image retries remain or are blocked",()=>{
 const from=app.indexOf("function imageRetryHint(item){"),to=app.indexOf("\nfunction ",from+10);
 assert.ok(from>=0&&to>from);
 const el=(tag,className,message)=>({tag,className,textContent:message,setAttribute(){}});
 const hint=new Function("imageReady","imageRetryRequested","el",app.slice(from,to)+";return imageRetryHint;")(()=>false,()=>false,el);
 const row={status:"explicada",image_retry:{state:"retry_pending",remaining:2,pre_send_failures:1}};
 assert.match(hint(row).textContent,/reintento automático pendiente · 2 envíos disponibles/);
 assert.match(hint(row).textContent,/fallos previos al envío 1\/3/);
 assert.match(hint({...row,image_retry:{state:"exhausted"}}).textContent,/agotados/);
 assert.match(hint({...row,image_retry:{state:"blocked"}}).textContent,/no habrá más intentos automáticos/);
 assert.match(hint({...row,image_retry:{state:"unknown"}}).textContent,/No se puede confirmar/);
 assert.equal(hint({...row,status:"pendiente"}),null);
 const queuedHint=new Function("imageReady","imageRetryRequested","el",app.slice(from,to)+";return imageRetryHint;")(()=>false,()=>true,el);
 assert.match(queuedHint({...row,image_retry:{state:"blocked"}}).textContent,/REI-IA solicitado: imagen en espera/);
 assert.match(queuedHint({...row,image_in_progress:true}).textContent,/reintento automático pendiente/);
 assert.match(css,/\.image-retry-status\{/);
 assert.match(built,/const hint=imageRetryHint\(item\)/);
});

test("an explained trend without an image offers separate copy prompt and paste actions",()=>{
 const start=app.indexOf("function manualImagePrompt(item){");
 const end=app.indexOf("\nfunction showManualImagePrompt(",start);
 assert.ok(start>=0&&end>start,"manual image prompt builder is present");
 const generate=new Function(app.slice(start,end)+"\nreturn manualImagePrompt;")();
 const identity="trv2-cf011150bc27382a31b3a6d8";
 const result=generate({trend_id:identity,name:"Anticorrupción",revision:2,
  explanation:"Anticorrupción investiga posibles contratos de Defensa. La causa de la tendencia no está confirmada. " .repeat(2)});
 assert.match(result,/TT_V2_IMAGE_MANUAL_V1 trv2-cf011150bc27382a31b3a6d8-r2/);
 assert.match(result,/Usa ImageGen AHORA/);
 assert.match(result,/Tendencia: Anticorrupción/);
 assert.match(result,/TEXTO EDITORIAL YA EXPLICADO/);
 assert.match(result,/no representes hipótesis como hechos/);
 assert.match(result,/No publiques en redes ni modifiques GitHub/);
 assert.throws(()=>generate({trend_id:identity,revision:3,name:"Anticorrupción",explanation:"Corto"}),/explicación completa/);
 assert.match(app,/["']publish-action image-prompt-action["'],["']Copiar prompt IA["']/);
 assert.match(app,/["']publish-action image-gpt-action["'],["']GPT IMA["']/);
 assert.match(app,/images\.href='https:\/\/chatgpt\.com\/images\/'/);
 assert.match(app,/images\.target='_blank'/);
 assert.match(app,/images\.rel='noopener noreferrer'/);
 assert.match(app,/if\(!imageReady\(item\)&&item\.image_suppressed!==true\)\{/);
 assert.match(app,/["']publish-action image-paste-action["'],["']Pegar IA["']/);
 assert.match(app,/navigator\.clipboard\.writeText\(prompt\)/);
 assert.match(app,/showManualImagePrompt\(prompt,item\)/);
 assert.match(built,/function manualImagePrompt\(item\)/);
 assert.match(css,/\.image-prompt-action\{/);
 assert.match(css,/\.image-gpt-action\{/);
});

test("incident card permits RE-X hints independently of explained RE-X",()=>{
 assert.match(app,/if\(item\.status==="incidencia"\)/);
 assert.match(app,/openReXDialog\(item,async hints/);
 assert.match(app,/\/api\/incident-rex/);
 assert.match(app,/incidentRequested\(item\)/);
 assert.match(app,/if\(item\.status!=="explicada"\)return;/);
});


test("Antonio Recio dossier with character count extracts the X-ready lead",()=>{
 const start=app.indexOf("function withoutInternalProvenance(text)");
 const end=app.indexOf("\n// Server-side marks",start);
 assert.ok(start>=0&&end>start,"editorial parser and tweet formatter are present");
 const renderEditorial=new Function(app.slice(start,end)+"\nreturn {editorial,tweetText};")();
 const raw=[
  "Antonio Recio",
  "",
  "ESTADO_CAUSA: CONFIRMADA ESTADO_X: NO_NECESARIO",
  "",
  "Explicación principal — apta para X (139 caracteres)",
  "",
  "El estreno hoy de la temporada 17 de 'La que se avecina' en Prime Video devuelve a Antonio Recio al centro de la conversación.",
  "",
  "Qué ha ocurrido",
  "La causa está razonablemente acreditada: el lunes 16 de noviembre de 2026 se estrena en España la temporada 17."
 ].join("\n");
 assert.equal(renderEditorial.editorial(raw),
  "El estreno hoy de la temporada 17 de 'La que se avecina' en Prime Video devuelve a Antonio Recio al centro de la conversación.");
 const formatted=renderEditorial.tweetText(raw,{trend_id:"trv2-"+"d".repeat(24),rank:8,name:"Antonio Recio",cause_status:"confirmada_declarada"});
 assert.match(formatted,/TT#8 ANTONIO RECIO es tendencia/);
 assert.match(formatted,/El estreno hoy de la temporada 17/);
 assert.doesNotMatch(formatted,/Explicación capturada; formato editorial pendiente/);
});

test("BUS-X is visible in the summary for all statuses and searches the literal trend name",()=>{
 assert.match(app,/const busX=el\("a","bus-x-link","BUS-X"\)/);
 assert.match(app,/encodeURIComponent\(item.name\)/);
 assert.match(app,/busX\.target="_blank"/);
 assert.match(app,/busX\.rel="noopener noreferrer"/);
 assert.match(app,/actionRow\.append\(busX\)/);
 assert.match(css,/\.bus-x-link\{/);
});
test("pending and active trends offer REI and RE-X without exposing publishing controls",()=>{
 const code=app.slice(app.indexOf('function makePublishButtons(card,item){'),app.indexOf('\nfunction render()'));
 assert.match(code,/item\.status==="pendiente"\|\|item\.status==="en_elaboracion"/);
 assert.match(code,/appendEditorialReButtons\(editing,item\)/);
 assert.match(app,/function appendEditorialReButtons\(editing,item\)/);
 assert.match(app,/mode:"x",hints/);
});
