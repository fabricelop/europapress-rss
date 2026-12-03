"use strict";
// Ranking y marcas R comparten la misma instantánea validada por el Worker.
const BASE="/api/state/";
const $=id=>document.getElementById(id);
const state={items:[],captured:null,open:null,rankingUnchanged:false,rankingChangeAt:null,reRequests:[],incidentRequests:[],incidentRetryRequests:[],imageRetryRequests:[],publications:{count:0,events:[]},manualImages:[]};
const newsViewMode=new URLSearchParams(location.search).get("view")==="noticias";
const PUBLIC_SITE='https://ttactualidad.rainyraven22.chatgpt.site';
function el(tag,className,content){const n=document.createElement(tag);if(className)n.className=className;if(content!==undefined)n.textContent=String(content);return n}
function valid(data){if(!data||data.project!=="ttactualidad-v2"||data.country!=="ES"||!Array.isArray(data.items)||data.items.length!==data.count||data.count<1||data.count>40)throw Error("Ranking no disponible");const ranks=new Set(data.items.map(x=>x.rank));if(ranks.size!==data.items.length||data.items.some(x=>!Number.isInteger(x.rank)||x.rank<1||x.rank>40||!x.name))throw Error("Ranking incoherente");return data}
function withoutInternalProvenance(text){
 return text
  .replace(/\b(?:figura|aparece|se encuentra) en (?:la relaci[oó]n|el listado|la lista|la clasificaci[oó]n) de tendencias (?:espa[nñ]olas|de Espa[nñ]a) (?:facilitad[ao]s? a|comunicad[ao]s? a|recibid[ao]s? por) TTActualidad\s*V2\.?/giu,"es tendencia en España.")
  .replace(/\b(?:figura|aparece|se encuentra) entre las tendencias (?:recibid[ao]s? por|facilitad[ao]s? a) TTActualidad\s*V2\.?/giu,"es tendencia en España.")
  .replace(/\b(?:seg[uú]n|para) TTActualidad\s*V2\b/giu,"según el listado de tendencias")
  .replace(/\bTTActualidad\s*V2\b/giu,"el listado de tendencias");
}
function capturedEditorial(raw){
 if(typeof raw!=="string")return "";
 return raw.replace(/\r\n?/g,"\n")
  .replace(/:::writing(?:\s*\{[^}\n]*\})?/giu,"")
  .replace(/(^|\s):::(?=\s|$)/gmu,"$1")
  // Remove ChatGPT editorial counters/hashtag diagnostics, not publishable prose.
  .replace(/(?:\s*[·|—–-]\s*)?\b\d{1,4}\s+caracteres\s*(?:[·|—–-]\s*)?sin\s+hashtags?\b\.?\s*$/gimu,"")
  .replace(/^\s*\d{1,4}\s+caracteres\s*$/gimu,"")
  .split("\n").map(line=>line.trim()
   .replace(/^#{1,6}\s+(?=\S)/u,"")
   .replace(/\*\*([^*\n]+)\*\*|__([^_\n]+)__/gu,"$1$2"))
  .filter(line=>!/^ESTADO_(?:CAUSA|X)\s*:/iu.test(line)
    &&! /^(?:Writing|Standard|Document)$/iu.test(line))
  .join("\n").replace(/\n{3,}/g,"\n\n").trim();
}
function isolateInlineEditorialSections(text){
 // Some captured chats flatten a whole dossier into one line. Restore a
 // boundary at an explicitly X-ready heading, even after a dossier title.
 return text.replace(/(?:Explicaci[oó]n principal|Hip[oó]tesis informativa principal)\s*(?:[—–:-]\s*)?(?:(?:texto\s+)?apt[ao]\s+para\s+X|para\s+X)(?:\s*\([^\n)]{0,100}\))?\s*:?\s*/giu,
  "\nExplicación principal — apta para X\n")
  // Long-form sections may also be flattened immediately after the X lead.
  .replace(/([^\n])\s+(?=(?:Explicaci[oó]n ampliada|Qu[eé] ha ocurrido|Qu[eé] sabemos|Fuentes consultadas|Fuentes verificadas|Fuentes HTTPS|Lo que se sabe|Contexto y fuentes)\s+(?:[A-ZÁÉÍÓÚÑ#]|https?:\/\/))/gu,"$1\n\n");
}
function hasEditorialMetadata(text){
 // This is a final fail-closed guard, shared by the visible text and P-X.
 return /\bficha (?:de investigaci[oó]n|editorial|informativa)\b|\bhip[oó]tesis informativa (?:principal|predominante)\b|\bexplicaci[oó]n principal\s*(?:[—–:-]\s*)?(?:(?:texto\s+)?apt[ao]\s+para\s+X|para\s+X)\b|\bESTADO_(?:CAUSA|X)\s*:/iu.test(text);
}
function editorial(raw){
 if(typeof raw!=="string"||!raw.trim())return "Explicación pendiente.";
 const s=isolateInlineEditorialSections(capturedEditorial(raw)), lines=s.split("\n");
 // ChatGPT sometimes returns an editorial dossier headed by "Explicación
 // principal — apta para X". The main line is inside that section; the
 // dossier title, certainty labels and publication rules are NOT tweet text.
 const primary=/^\s*Explicaci[oó]n principal(?:\s*(?:[—–:-]\s*(?:apta|apto|texto\s+apto)\s+para\s+X|para\s+X))?(?:\s*\([^\n)]*\))?\s*:?\s*$/i;
 const secondary=/^\s*(?:Texto(?: editorial| propuesto)?(?: para LISTAS)?|Explicaci[oó]n para LISTAS|Explicaci[oó]n editorial|Explicaci[oó]n period[ií]stica(?:\s*(?:[—–:-]\s*)?LISTAS| para LISTAS)?|Texto para LISTAS)\s*:?\s*$/i;
 const primaryIndices=[],secondaryIndices=[];
 for(let i=0;i<lines.length;i++){
  if(primary.test(lines[i]))primaryIndices.push(i);
  else if(secondary.test(lines[i]))secondaryIndices.push(i);
 }
 // A recognised X-ready section is authoritative. Never use later dossier
 // sections as a fallback if that section happens to be empty or malformed.
 const candidates=[...primaryIndices.reverse(),...secondaryIndices.reverse()];
 if(!candidates.length)candidates.push(-1);
 for(const from of candidates){
  let out=[],started=false,hasProse=false;
  for(let i=from+1;i<Math.min(lines.length,from+24);i++){
   const line=lines[i].trim().replace(/^(?:(?:Writing|Standard|Document)\s+)+(?=\S)/iu,"");
   if(!line){
    // The X-ready lead is a standalone paragraph. Subsequent paragraphs and
    // their headings are context for LISTAS, never the P-X publication text.
    if(from>=0&&primary.test(lines[from])&&started)break;
    if(started&&out[out.length-1]!=="")out.push("");
    continue;
   }
   if(/^(?:Writing|Standard|Document|Texto editorial|Causa confirmada|Causa predominante acreditada)$/i.test(line))continue;
   if(/^(?:\s*¿?Por qu[eé] es tendencia\??|(?:¿?Qu[eé] ha ocurrido\??)|Qu[eé] sabemos|Lo que se sabe|Lo que no sabemos|Causa de la tendencia|Explicaci[oó]n principal|Explicaci[oó]n ampliada|Explicaci[oó]n period[ií]stica|Contraste cronol[oó]gico|Fuentes verificadas|Fuentes consultadas|Fuentes HTTPS|Fuentes verificables|Fuentes y contraste|Control editorial|Conclusi[oó]n|Resultado(?: editorial| de la prueba)?|Presencia de la tendencia|L[ií]mite:|La causa est[aá]|La coincidencia temporal|Verificaci[oó]n|Referencias|Notas de cautela|Contexto y fuentes|Cronolog[ií]a|Justificaci[oó]n|Contexto adicional)/i.test(line))break;
   if(/^https?:\/\//i.test(line)||/^www\./i.test(line))break;
   if(/^(?:Tendencia:|Identificador:|Revisi[oó]n:|ESTADO_|ID:|Fecha:|Ficha editorial|Solo LISTAS|Sin publicaci[oó]n autom[aá]tica|Causa (?:identificada|probable|confirmada|no confirmada)|\d{1,2} de \p{L}+ de 20\d{2}\b)/iu.test(line))continue;
   if(/^[^\n]{1,100}\s+[—–]\s+Ficha editorial\s*$/iu.test(line))continue;
   if(!started&&line.length<40&&!line.startsWith("#")&&!/^(?:TT#|🌶)/u.test(line))continue;
   if(line.length>70)hasProse=true;
   started=true;
   out.push(line.replace(/^Hashtags:\s*/i,"").replace(/^(?:Remate|Chiste)(?:\s+[^:]{1,35})?:\s*/iu,""));
   if(line.includes("🌶"))break;
  }
  const value=out.join("\n").trim();
  if(hasProse&&value.length>60&&/[.!?]/u.test(value)&&!hasEditorialMetadata(value))
   return withoutInternalProvenance(value);
 }
 return "Explicación capturada; formato editorial pendiente de adaptar.";
}
const WEB_URL="https://ttactualidad.rainyraven22.chatgpt.site/tendencias/";
function trendPermalink(item){
 // The permanent V1 Site route uses a validated ID, never a changing rank,
 // a localized name or a revision that can become outdated.
 const id=item?.trend_id;
 return /^trv2-[a-f0-9]{24}$/.test(id||"")?WEB_URL+id:null;
}
function xLength(value){
 // URLs count as 23 characters in X; normal JS length is conservative for emoji.
 return value.replace(/https?:\/\/\S+/gu,"X".repeat(23)).length;
}
function completeProse(text,maxLength){
 const source=text.replace(/\s+/g," ").trim();
 if(xLength(source)<=maxLength)return source;
 // Never publish prose cut mid-sentence or with an ellipsis.
 const sentences=source.match(/[^.!?]+[.!?]+(?:[»”"']|$)?/gu)||[];
 let full="";
 for(const sentence of sentences){
  const candidate=(full+" "+sentence.trim()).trim();
  if(xLength(candidate)>maxLength)break;
  full=candidate;
 }
 if(full)return full;
 // Older, long editorial sentences: allow a complete independent first clause.
 let clause="";
 for(const match of source.matchAll(/[,;:]\s+|\s+[—–]\s+/gu)){
  const candidate=source.slice(0,match.index).trim();
  if(xLength(candidate+".")<=maxLength)clause=candidate;
 }
 if(clause&&!/\b(?:y|o|de|del|con|por|para|en|que|a|su|las|los|un|una)$/iu.test(clause))
  return clause.replace(/[,:;]$/u,"")+".";
 return "";
}
function trimTrendBoilerplate(text){
 // Only remove caveats about why a term is trending, never uncertainty about
 // the underlying facts. The stored editorial dossier stays unchanged.
 const trailing=/(?:\s+|^)(?:No se confirma que [^.]{0,70}(?:impuls[ae]|explique|provoque|motive) (?:la|esta) tendencia|No (?:se confirma|est[aá] confirmado) (?:el motivo|la causa) de (?:la|esta) tendencia|La causa concreta de (?:la|esta) tendencia no est[aá] confirmada)\.?\s*$/iu;
 const redundant=String.raw`(?:ser (?:el|la) (?:motivo|causa|raz[oó]n) de (?:la|esta) tendencia|explicar (?:la|esta|su) tendencia|explicar por qu[eé] (?:es|aparece como) tendencia|explicar su presencia entre las tendencias)`;
 const sentence=new RegExp(String.raw`\.\s+(?:(?:Esto|Eso|Este hecho|Esta noticia|Esta coincidencia|Todo ello)\s+)?(?:podr[ií]a|puede)\s+${redundant}\.\s*$`,"iu");
 const clause=new RegExp(String.raw`(?:,\s*|;\s*|\s+[—–]\s+)(?:(?:lo que|algo que|que|y eso|y esto)\s+)?(?:podr[ií]a|puede)\s+${redundant}\.\s*$`,"iu");
 let shortened=String(text||"").replace(trailing,"").trim();
 shortened=shortened.replace(sentence,".").replace(clause,".").trim();
 return shortened.length>=25?shortened:text;
}
function tweetText(raw,item){
 const permalink=trendPermalink(item);
 // Do not substitute the homepage or old GitHub Pages site if identity fails.
 if(!permalink)return "Explicación capturada; enlace permanente de tendencia no válido.";
 const extracted=editorial(raw);
 const adapted=publishableText(extracted)?null:dossierSummary(raw,item);
 // Never fall back to an unsafe raw capture when the dossier adapter fails.
 const source=publishableText(extracted)?extracted:
  publishableText(adapted?.prose)?adapted.prose:extracted.startsWith("Explicación pendiente")?extracted:
  "Explicación capturada; formato editorial pendiente de adaptar.";
 if(source.startsWith("Explicación pendiente")||source.startsWith("Explicación capturada"))return source;
 const rank=Number.isInteger(item?.rank)?item.rank:0;
 const name=String(item?.name||"TENDENCIA").toLocaleUpperCase("es-ES").trim();
 const lines=source.split("\n").map(x=>x.trim()).filter(Boolean);
 const jokeLine=lines.find(x=>x.includes("🌶"))||"";
 // Editorial notes are metadata: never send labels such as "Remate suave" to X.
 const joke=jokeLine.replace(/^(?:Remate|Chiste)(?:\s+[^:]{1,35})?:\s*/iu,"").trim();
 const hashLine=lines.filter(x=>!x.includes("🌶")&&(/^(?:Hashtags:\s*)?#\S+/i.test(x)||/^Hashtags:\s*#/i.test(x))).map(x=>x.replace(/^Hashtags:\s*/i,"").trim()).join(" ");
 const hashes=[...new Set((hashLine.match(/#[\p{L}\p{N}_]+/gu)||[]))].join(" ");
 let prose=lines.filter(x=>!x.includes("🌶")&&!/^Hashtags:\s*/i.test(x)&&!/^\s*#[\p{L}\p{N}_]+(?:\s+#[\p{L}\p{N}_]+)*\s*$/u.test(x)).join(" ").replace(/\s+/g," ").trim();
 prose=trimTrendBoilerplate(prose);
 // Metadata wins over wording: never present a probable cause as established.
 const startsWithName=prose.toLocaleUpperCase("es-ES").startsWith(name+" ");
 const initial=startsWithName?prose.slice(name.length).trim():prose;
 const uncertain=adapted?.uncertain===true||/^\s*ESTADO_CAUSA\s*:\s*NO_CONFIRMADA\s*$/im.test(String(raw||""))
  ||item?.cause_status==="no_confirmada"
  ||/^podr[íi]a ser tendencia\b/iu.test(initial);
 const prefix="TT#"+rank+" "+name+(uncertain?"":" es tendencia");
 // Remove an already written lead only if it is the same trend and prefix.
 prose=prose.replace(/^TT#\d+\s+/iu,"");
 const lead=name+" ES TENDENCIA";
 if(prose.toLocaleUpperCase("es-ES").startsWith(lead)){
  const rest=prose.slice(lead.length).replace(/^\s*[:,]?\s*/u,"");
  prose=uncertain?"podría ser tendencia"+(rest?" "+rest:""):rest;
 }
 // Preserve grammatical meaning when the raw text begins with its own trend name.
 else if(prose.toLocaleUpperCase("es-ES").startsWith(name+" ")){
  const rest=prose.slice(name.length).trim();
  if(uncertain){
   prose=/^es tendencia\b/iu.test(rest)?rest.replace(/^es tendencia\b/iu,"podría ser tendencia")
    :/^(?:por|porque|tras|ante|debido|en |al |a raíz)/iu.test(rest)?"podría ser tendencia "+rest:rest;
  }else prose=/^(?:por|porque|tras|ante|debido|en |al |a raíz)/iu.test(rest)?rest:"porque "+rest;
 }
 if(!prose)return prefix+".\n"+permalink;
 // Reserve X's URL-weighted space before fitting whole factual sentences.
 // The permanent link is mandatory, never an optional trailing afterthought.
 const explanation=completeProse(prose,280-xLength(prefix)-xLength(permalink)-3);
 if(!explanation)return prefix+". Consulta la explicación íntegra en la ficha.\n"+permalink;
 // Priority: full explanation, then complete punchline, then whole tags;
 // the permanent link is always included at the very end.
 const joinsDirectly=uncertain?/^podr[íi]a ser tendencia\b/iu.test(explanation)
  :/^(?:porque |por |tras |ante |debido |en |al |a raíz)/iu.test(explanation);
 const parts=[prefix+(joinsDirectly?" ":": ")+explanation];
 for(const component of [joke,hashes]){
  if(component&&xLength(parts.join("\n")+"\n"+component+"\n"+permalink)<=280)parts.push(component);
 }
 parts.push(permalink);
 return parts.join("\n");
}
function publishableText(text){
 return !!text&&!/^Explicación (?:pendiente|capturada)/u.test(text)&&!hasEditorialMetadata(text);
}
function dossierSummary(raw,item){
 const lines=capturedEditorial(raw).split("\n");
 // Prefer the dossier's own explicit hypothesis to unrelated schedule facts.
 // This works for any topic; no trend names or topic-specific prose are used.
 const hypothesis=lines.map(line=>line.match(/^Hip[oó]tesis (?:principal|predominante)\s*:\s*(.+)$/iu))
  .find(Boolean)?.[1];
 if(hypothesis&&hypothesis.length>12&&!/https?:|ESTADO_|Ficha editorial/iu.test(hypothesis)&&!hasEditorialMetadata(hypothesis)){
  const text=hypothesis.replace(/[.!?]+$/u,"");
  return {prose:"Posible relación: "+text+".",uncertain:true};
 }
 const confirmed=/^\s*ESTADO_CAUSA\s*:\s*CONFIRMADA\s*$/imu.test(String(raw||""))
  &&item?.cause_status!=="no_confirmada";
 for(let i=0;i<lines.length;i++){
  if(!/^(?:Qu[eé] sabemos|Qu[eé] ha ocurrido|Resumen(?: breve| editorial)?|Explicaci[oó]n period[ií]stica)\s*:?$/iu.test(lines[i]))continue;
  const paragraph=[];
  for(let j=i+1;j<lines.length;j++){
   const line=lines[j].trim();
   if(!line){if(paragraph.length)break;continue;}
   if(/^(?:https?:|Fuentes|Comprobaci[oó]n|Enlaces|Verificaci[oó]n|Destino editorial|Valoraci[oó]n)/iu.test(line))break;
   if(/^\+?\d+$|^\d{1,2} de \p{L}+ de 20\d{2}$/iu.test(line))continue;
   paragraph.push(line);
  }
  const prose=paragraph.join(" ");
  if(prose.length>60&&/[.!?]/u.test(prose)&&!hasEditorialMetadata(prose))return {prose,uncertain:!confirmed};
 }
 return null;
}
// Public narrative must not expose the investigator's search/HTTP diagnostics.
function hasResearchProcessComment(text){
 return /\b(?:X\s+(?:result[oó]|est[aá]|fue)\s+inaccesible|b[uú]squedas?\s+(?:directas?\s+|externas?\s+|realizadas?\s+)*(?:en\s+X\s+)?(?:no\s+(?:permitieron|arrojaron)|devolvi[oó]|devolvieron)\s+(?:un\s+error|error|resultados?\s+verificables?|recuperar|localizar|consultar)|(?:no\s+se\s+ha(?:n)?\s+podido|no\s+hemos\s+podido|no\s+he\s+podido|no\s+fue\s+posible)\s+(?:consultar|acceder|localizar|recuperar|leer|verificar|comprobar|determinar)\b[^.!?\n]{0,180}\b(?:X\b|publicaciones\b|posts\b|b[uú]squedas\b|volumen de menciones\b)|(?:tras|despu[eé]s de)\s+(?:realizar|hacer|efectuar)\s+(?:varias\s+)?b[uú]squedas)\b/iu.test(text);
}
function cleanLongResearchProcess(text){
 // A narrow trailing diagnostic may be removed when the remaining sentence
 // already expresses the uncertainty. Otherwise fall back to the short lead.
 const paragraphs=text.split(/\n{2,}/u), cleaned=[];
 for(const p of paragraphs){
  const sentences=p.split(/(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÑ¿¡])/u), kept=[];
  for(let sentence of sentences){
   if(!hasResearchProcessComment(sentence)){kept.push(sentence);continue;}
   const suffix=sentence.match(/,\s*aunque\s+(?:no se ha podido|no hemos podido|no fue posible)\s+(?:determinar|consultar|verificar|comprobar|localizar|recuperar)\b[^.!?]*[.!?]?$/iu);
   if(suffix&&/\b(?:podr[íi]a[n]?|quiz[aá]s?|posiblemente|probablemente)\b/iu.test(sentence.slice(0,suffix.index))){
    sentence=sentence.slice(0,suffix.index).trim()+".";
    if(!hasResearchProcessComment(sentence)){kept.push(sentence);continue;}
   }
   // Only standalone, unmistakable first-person/impersonal process notes.
   if(/^(?:La[s]?\s+b[uú]squedas?|No se ha[n]? podido|No hemos podido|No he podido|No fue posible|X (?:result[oó]|fue|est[aá]) inaccesible)\b/iu.test(sentence))continue;
   return "";
  }
  if(kept.length)cleaned.push(kept.join(" "));
 }
 return cleaned.join("\n\n").trim();
}
function longEditorialText(raw){
 // Only the explicit new section can override the existing web preview.
 // Old captures keep their exact previous display and X never uses this section.
 const lines=isolateInlineEditorialSections(capturedEditorial(raw)).split("\n");
 const start=lines.findIndex(line=>/^Explicaci[oó]n ampliada\s*:?$/iu.test(line));
 if(start<0)return "";
 const out=[];
 for(const rawLine of lines.slice(start+1)){
  const line=rawLine.trim();
  if(/^(?:Fuentes(?:\b|\s)|Referencias\b|Enlaces\b|Control editorial\b|Investigaci[oó]n y contraste\b|Verificaci[oó]n\b|https?:\/\/|Hashtags\s*:|Remate\s*:)/iu.test(line))break;
  if(/^(?:Identificador|Revisi[oó]n|Estado|Certeza|ESTADO_[A-Z_]+|ID|Fecha)\s*:/iu.test(line)||/^#[\p{L}\p{N}_]+/u.test(line))continue;
  const clean=line.replace(/https?:\/\/\S+/giu,"").trim();
  if(hasEditorialMetadata(clean))return "";
  out.push(clean);
 }
 const value=cleanLongResearchProcess(withoutInternalProvenance(out.join("\n").replace(/\n{3,}/g,"\n\n").trim()));
 return value.length>=80&&/[.!?]/u.test(value)?value:"";
}
function explanationText(raw,item){
 const extended=longEditorialText(raw);
 if(extended)return extended;
 const short=tweetText(raw,item);
 return hasResearchProcessComment(short)?"Explicación pendiente de adaptar.":short;
}
// Server-side marks: same state on every authenticated browser and device.
let redMarks={};
let trendsWithoutR=false;
function applyTrendRedFilter(){
 const root=$("results");if(!root)return;
 const cards=[...root.querySelectorAll("details.trend")];
 for(const card of cards)card.hidden=trendsWithoutR&&card.classList.contains("marked-red");
 let empty=$("trends-filter-empty");
 if(!empty&&cards.length){empty=el("p","loading","No hay tendencias sin marca roja.");empty.id="trends-filter-empty";empty.hidden=true;root.append(empty);}
 if(empty)empty.hidden=!trendsWithoutR||!cards.length||cards.some(card=>!card.hidden);
}
if(!newsViewMode){const filterButton=$("red-filter");if(filterButton)filterButton.addEventListener("click",()=>{
 trendsWithoutR=!trendsWithoutR;
 filterButton.setAttribute("aria-pressed",String(trendsWithoutR));
 filterButton.textContent=trendsWithoutR?"Mostrar todo":"Solo sin R";
 filterButton.title=trendsWithoutR?"Mostrar todas las tendencias":"Mostrar únicamente tendencias sin marca roja";
 applyTrendRedFilter();
});}
let refreshing=false;
function markStamp(item){return typeof item.entered_top30_at==="string"?item.entered_top30_at:""}
function isMarked(item){return markedDuringCurrentStay(item,redMarks)}
function markedDuringCurrentStay(item,marks){
 const entered=Date.parse(item.entered_top30_at||"");
 const marked=Date.parse(marks[item.trend_id]||"");
 return Number.isFinite(entered)&&Number.isFinite(marked)&&marked>=entered;
}
function countTop30WithoutR(items,marks){
 const top=items.filter(item=>Number.isInteger(item.rank)&&item.rank>=1&&item.rank<=30);
 if(top.length!==30)return null;
 return top.reduce((count,item)=>count+(markedDuringCurrentStay(item,marks)?0:1),0);
}
function updateTop30WithoutRCounter(){
 const node=$("top30-without-r");
 if(!node)return;
 const remaining=countTop30WithoutR(state.items,redMarks);
 if(remaining===null){node.textContent="—/30";node.title="Contador de Tendencias pendiente de actualizar";node.hidden=false;return;}
 node.textContent=remaining+"/30";
 node.title=remaining+" tendencias del Top 30 sin marca roja R";
 node.setAttribute("aria-label",node.title);
 node.hidden=false;
}
function updateNewsAfterRedCounter(count){
 const node=$("news-after-red");
 if(!node)return;
 if(!Number.isSafeInteger(count)||count<0){node.hidden=true;return;}
 node.textContent=String(count);
 node.title=count+" noticias nuevas sin R desde la más reciente marcada en rojo";
 node.setAttribute("aria-label",node.title);
 node.hidden=false;
}
let newsCounterCheckedAt=0,newsCounterPending=null;
async function loadNewsAfterRedCounter(){
 // This badge is unrelated to trend actions; do not download 40 news rows
 // for every such action. A deliberate refresh still checks it immediately.
 if(newsCounterPending)return newsCounterPending;
 if(newsCounterCheckedAt&&Date.now()-newsCounterCheckedAt<300000)return;
 const pending=(async()=>{
 const response=await fetch("/api/news-master?page=1",{cache:"no-store",credentials:"same-origin"});
 if(!response.ok)throw Error("Contador de noticias no disponible");
 const data=await response.json();
 if(data.project!=="ttittulares-v2"||data.kind!=="master_news"||!Number.isSafeInteger(data.unmarked_since_last_red))throw Error("Contador de noticias incoherente");
 updateNewsAfterRedCounter(data.unmarked_since_last_red);
 newsCounterCheckedAt=Date.now();
 })();
 newsCounterPending=pending;
 try{await pending;}finally{if(newsCounterPending===pending)newsCounterPending=null;}
}
addEventListener("ttv2:news-master-refreshed",event=>{updateNewsAfterRedCounter(event.detail?.count);newsCounterCheckedAt=Date.now();});
async function loadSharedMarks() {
 const res=await fetch("/api/marks",{cache:"no-store",credentials:"same-origin"});
 if(!res.ok)throw Error("No se pueden sincronizar las marcas R (HTTP "+res.status+")");
 const data=await res.json();
 if(!data.marks||typeof data.marks!=="object")throw Error("Respuesta de marcas no válida");
 redMarks=data.marks;
}
async function loadReRequests(){
 const res=await fetch("/api/re-explain",{cache:"no-store",credentials:"same-origin"});
 if(!res.ok)throw Error("No se puede consultar REI-T (HTTP "+res.status+")");
 const data=await res.json();
 if(!Array.isArray(data.requests))throw Error("Respuesta REI-T no válida");
 state.reRequests=data.requests;
}
async function loadIncidentRequests(){
 const res=await fetch("/api/incident-rex",{cache:"no-store",credentials:"same-origin"});
 if(!res.ok)throw Error("No se pueden consultar las pistas pendientes (HTTP "+res.status+")");
 const data=await res.json();
 if(!Array.isArray(data.requests))throw Error("Solicitudes de incidencias no válidas");
 state.incidentRequests=data.requests;
}
async function loadIncidentRetryRequests(){
 const res=await fetch("/api/incident-retry",{cache:"no-store",credentials:"same-origin"});
 if(!res.ok)throw Error("No se pueden consultar los reintentos manuales (HTTP "+res.status+")");
 const data=await res.json();
 if(!Array.isArray(data.requests))throw Error("Respuesta de reintentos no válida");
 state.incidentRetryRequests=data.requests;
}
async function loadImageRetryRequests(){
 const res=await fetch("/api/trend-image-retry",{cache:"no-store",credentials:"same-origin"});
 if(!res.ok)throw Error("No se pueden consultar las solicitudes REI-IA");
 const data=await res.json();
 if(!Array.isArray(data.requests))throw Error("Respuesta REI-IA no válida");
 state.imageRetryRequests=data.requests;
}
function imageRetryRequested(item){
 return state.imageRetryRequests.some(row=>{
  if(row.trend_id!==item.trend_id||row.revision!==item.revision)return false;
  const requested=Date.parse(row.requested_at);
  // Older Windows projections may not yet contain image_incident_at. D1's
  // persisted one-shot request, not that optional projection, owns the badge.
  if(Number.isFinite(requested))return requested<=Date.now()&&Date.now()-requested<3*60*60*1000;
  return row.incident_at===item.image_incident_at;
 });
}
function incidentRequested(item){
 return state.incidentRequests.some(row=>row.trend_id===item.trend_id&&row.base_revision===item.revision);
}
function incidentRetryRequested(item){
 return state.incidentRetryRequests.some(row=>row.trend_id===item.trend_id&&row.base_revision===item.revision);
}
function publicationEventsForDisplay(events,news){
 return news?events.slice().sort((a,b)=>a.pressed_at_ms-b.pressed_at_ms):events;
}
function renderPublications(){
 const data=state.publications;
 const summary=$("publication-summary");
 summary.textContent="PU · "+data.count+" / 24 h";
 summary.title="Ver "+data.count+" publicaciones de "+(newsViewMode?"Noticias":"Tendencias")+" registradas en las últimas 24 horas móviles";
 $("publication-heading").textContent="Publicaciones de "+(newsViewMode?"Noticias":"Tendencias")+" · últimas 24 horas";
 const list=$("publication-history");list.replaceChildren();
 for(const event of publicationEventsForDisplay(data.events,newsViewMode)){
  const date=new Date(event.pressed_at_ms);
  if(!Number.isFinite(date.getTime()))continue;
  const when=new Intl.DateTimeFormat("es-ES",{timeZone:"Europe/Madrid",dateStyle:"short",timeStyle:"medium"}).format(date);
  const entry=el("li","",when+" · "+String(newsViewMode?(event.news_title||"Noticia"):(event.trend_name||"Tendencia")));
  list.append(entry);
 }
 if(!list.children.length)list.append(el("li","","Ninguna publicación registrada en las últimas 24 horas."));
}
async function loadPublications(){
 const res=await fetch(newsViewMode?"/api/news-publication-count":"/api/publication-count",{cache:"no-store",credentials:"same-origin"});
 if(!res.ok)throw Error("Contador de publicaciones no disponible (HTTP "+res.status+")");
 const data=await res.json();
 if(!Number.isSafeInteger(data.count)||!Array.isArray(data.events))throw Error("Contador de publicaciones incoherente");
 state.publications=data;
 renderPublications();
 updateTopicIcons();
}
function updateTopicIcons(){
 const live=new Map(state.items.map(item=>[item.trend_id,item]));
 for(const card of document.querySelectorAll("details.trend")){
  card.querySelectorAll(".topic-link-icon").forEach(node=>node.remove());
  const item=live.get(card.dataset.trendId);
  if(!item||item.re_in_progress===true||reResetPending(item)||incidentRequested(item)||incidentRetryRequested(item)||imageRetryRequested(item))continue;
  const names=[...new Set((state.publications?.links||[]).filter(link=>{
   const source=live.get(link.origin_trend_id);
   return link.trend_id===item.trend_id&&link.revision===item.revision&&
    source?.revision===link.origin_revision&&source.status==="explicada"&&
    source.re_in_progress!==true&&!reResetPending(source)&&!incidentRequested(source)&&!incidentRetryRequested(source)&&!imageRetryRequested(source);
  }).map(link=>link.origin_name).filter(Boolean))];
  if(!names.length)continue;
  const head=card.querySelector(".trend-status-row");
  if(!head)continue;
  const icon=el("button","topic-link-icon","🔗");
  icon.type="button";
  icon.title="Mismo tema que una tendencia publicada: "+names.join(", ");
  icon.setAttribute("aria-label",icon.title);
  icon.addEventListener("click",event=>{
   event.preventDefault();event.stopPropagation();
   window.alert("Relacionada con "+(names.length===1?"la tendencia publicada":"las tendencias publicadas")+":\n"+names.map(name=>"• "+name).join("\n"));
  });
  head.append(icon);
 }
}
async function loadManualImages(){
 const res=await fetch(PUBLIC_SITE+'/api/manual-v2-image/catalog',{cache:'no-store',credentials:'omit'});
 if(!res.ok)throw Error('Catálogo manual HTTP '+res.status);
 const data=await res.json();
 if(data.schema_version!==1||!Array.isArray(data.images))throw Error('Catálogo manual inválido');
 state.manualImages=data.images.filter(x=>/^trv2-[a-f0-9]{24}$/.test(x.trend_id)&&
   Number.isSafeInteger(x.revision)&&/^[a-f0-9]{64}$/.test(x.sha256)&&
   x.image_url===PUBLIC_SITE+'/images/v2-manual/'+x.trend_id+'-r'+x.revision+'-'+x.sha256.slice(0,12)+'.'+({'image/png':'png','image/jpeg':'jpg','image/webp':'webp'}[x.mime]||''));
}
function applyManualImages(){
 for(const item of state.items){
  const saved=state.manualImages.find(x=>x.trend_id===item.trend_id&&x.revision===item.revision);
  item.manual_image_url=saved?.image_url||null;
 }
}
function reRequested(item){
 return state.reRequests.some(row=>row.trend_id===item.trend_id&&row.base_revision===item.revision);
}
function reResetPending(item){return item.re_in_progress===true||reRequested(item)}
async function toggleRedMark(item,card,button){
 if(button.disabled)return;
 button.disabled=true;
 const next=!isMarked(item);
 try{
  const res=await fetch("/api/marks",{method:"POST",credentials:"same-origin",headers:{"content-type":"application/json","x-ttv2-action":"1"},body:JSON.stringify({trend_id:item.trend_id,entered_top30_at:markStamp(item),marked:next})});
  if(!res.ok)throw Error("HTTP "+res.status);
  const saved=await res.json();
  if(next)redMarks[item.trend_id]=saved.marked_at||markStamp(item);else delete redMarks[item.trend_id];
  if(next&&item.delay){await refresh();return;}
  // Another tab/device can change the same R; reload server truth on refresh.
  card.classList.toggle("marked-red",next);
  button.setAttribute("aria-pressed",String(next));
  button.setAttribute("aria-label",next?"Quitar marca roja de "+item.name:"Marcar en rojo "+item.name);
  button.title=next?"Quitar marca roja":"Marcar en rojo";
  updateTop30WithoutRCounter();
  applyTrendRedFilter();
 }catch(error){
  $("notice").textContent=error.message==="HTTP 409"?
   "El Top 30 ha cambiado desde que abriste esta lista. Actualiza para marcar las tendencias vigentes.":
   "No se ha guardado la marca R. Comprueba la conexión e inténtalo de nuevo.";
  $("notice").hidden=false;
 }finally{button.disabled=false}
}
function spanishStamp(value){
 const date=new Date(value);
 return Number.isFinite(date.getTime())?new Intl.DateTimeFormat("es-ES",{timeZone:"Europe/Madrid",day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"}).format(date):null;
}
function explanationTime(item){
 if(item.status!=="explicada"||!item.captured_at)return null;
 const stamp=spanishStamp(item.captured_at);
 if(!stamp)return null;
 const e=el("time","explained-at","Explicada el: "+stamp);
 e.dateTime=item.captured_at;
 e.title="Explicación guardada: "+stamp+" (hora peninsular)";
 e.setAttribute("aria-label",e.title);
 return e;
}
function previousExplanationTime(item){
 if(!item.previous_explained_at)return null;
 const stamp=spanishStamp(item.previous_explained_at);
 if(!stamp)return null;
 const e=el("time","previous-explained-at","Explicación anterior: "+stamp);
 e.dateTime=item.previous_explained_at;
 e.title="Explicación de una revisión anterior: "+stamp+" (hora peninsular)";
 e.setAttribute("aria-label",e.title);
 return e;
}
function explanationAgeIndicator(item){
 if(item.status!=="explicada"||!item.captured_at||!item.entered_top30_at)return null;
 const entered=Date.parse(item.entered_top30_at),explained=Date.parse(item.captured_at);
 if(!Number.isFinite(entered)||!Number.isFinite(explained))return null;
 const delta=entered-explained;
 let tone="current",label="VIGENTE",detail="La explicación se guardó durante la entrada actual al Top 30.";
 if(delta>24*60*60*1000){
  tone="old";label="ANTIGUA";detail="La explicación es más de 24 horas anterior a la entrada actual. Valora REI-T.";
 }else if(delta>0){
  tone="review";label="REVISAR";detail="La explicación es anterior a la entrada actual. Valora REI-T.";
 }
 const badge=el("span","explanation-age age-"+tone,label);
 badge.title=detail;
 badge.setAttribute("aria-label",label+". "+detail);
 return badge;
}
function movementIndicator(item){
 const meta=item._rankingMeta||{};
 const previous=Number.isInteger(item.previous_rank) && item.previous_rank>=1 && item.previous_rank<=40?item.previous_rank:null;
 let label="—",description="Sin captura anterior comparable",kind="unknown";
 if(previous!==null){
  const difference=previous-item.rank;
  if(difference>0){label="↑ "+difference;description="Sube "+difference+" puesto"+(difference===1?"":"s")+" desde el "+previous;kind="up"}
  else if(difference<0){label="↓ "+(-difference);description="Baja "+(-difference)+" puesto"+(difference===-1?"":"s")+" desde el "+previous;kind="down"}
  else{label="—";description="Sin nuevo cambio de posición acreditado";kind="same"}
 }else if(["reentry","short_return"].includes(item.movement)){
  label="Vuelve";description="Regresa al Top 30 después de haber salido";kind="return";
 }else if(item.movement==="entry"){
  label="Nueva";description="Entra por primera vez en el Top 30";kind="entry";
 }
 if(meta.rankingUnchanged){
  const stamp=meta.rankingChangeAt?spanishStamp(meta.rankingChangeAt):null;
  description+=". Última consulta con Top 30 idéntico; se conserva la comparación anterior"+(stamp?" ("+stamp+")":"");
 }
 const badge=el("span","movement-indicator "+kind+(meta.rankingUnchanged?" held":""),label);
 badge.title=description;
 badge.setAttribute("aria-label",description);
 return badge;
}
function top30Since(item){
 const stamp=spanishStamp(item.entered_top30_at);
 if(!stamp)return null;
 const returning=["reentry","short_return"].includes(item.movement);
 const node=el("time","entered-top30",(returning?"Regresó al Top 30 el: ":"En el Top 30 desde: ")+stamp);
 node.dateTime=item.entered_top30_at;
 node.title=(returning?"Último regreso al Top 30: ":"Entrada en el Top 30: ")+stamp+" (hora peninsular)";
 return node;
}
function attachGeneratedImage(card,item){
  // Only request the original if this editorial revision has a verified image.
  if(!imageReady(item))return;
  const wrap=el("div","trend-generated-image");
  const status=el("p","image-load-status","Cargando imagen IA…");
  status.setAttribute("role","status");
  const picture=el("img","generated-original");
  picture.alt="Ilustración editorial de "+item.name;
  // An image with loading=lazy inside a display:none parent might never
  // be requested, and the load event can never make that parent visible.
  picture.loading="eager";
  picture.decoding="async";
  picture.hidden=true;
  picture.addEventListener("load",()=>{picture.hidden=false;wrap.classList.add("loaded");status.hidden=true});
  picture.addEventListener("error",()=>{
   picture.hidden=true;wrap.classList.remove("loaded");
   status.hidden=false;status.textContent="No se pudo cargar la imagen IA. Cierra y vuelve a abrir la ficha para reintentar.";
   requested=false;
  });
  wrap.append(status,picture);card.append(wrap);
  let requested=false;
  const openImage=()=>{
   if(requested||!card.open)return;
   requested=true;
   picture.src=item.manual_image_url||"/api/image/"+encodeURIComponent(item.trend_id)+"?revision="+item.revision;
  };
  card.addEventListener("toggle",openImage);
  openImage();
}
function imageReady(item){
 return (item.image_available===true||!!item.manual_image_url)&&item.image_suppressed!==true&&
   !reResetPending(item)&&item.status==="explicada"&&
   /^trv2-[a-f0-9]{24}$/.test(item.trend_id)&&
   Number.isSafeInteger(item.revision)&&item.revision>=1;
}
function imageRetryHint(item){
 if(item.status!=="explicada"||imageReady(item)||item.image_suppressed===true)return null;
 const retry=item.image_retry||{};
 let message;
 if(imageRetryRequested(item)&&item.image_in_progress!==true){
  message="REI-IA solicitado: imagen en espera. La explicación sigue intacta; la generación comenzará cuando haya turno.";
 }else switch(retry.state){
  case "generating":message="Imagen IA: generándose automáticamente.";break;
  case "retry_pending":
   message="Imagen IA: reintento automático pendiente · "+retry.remaining+" envíos disponibles de 3";
   if(Number.isInteger(retry.pre_send_failures)&&retry.pre_send_failures>0)
    message+=" · fallos previos al envío "+retry.pre_send_failures+"/3";
   message+=".";break;
  case "exhausted":message="Imagen IA: intentos automáticos agotados. Puedes generar y pegar la imagen manualmente.";break;
  case "blocked":message="Imagen IA: intento no verificable; no habrá más intentos automáticos hasta revisión manual.";break;
  case "pending":message="Imagen IA: pendiente de generación automática.";break;
  default:message="Imagen IA: todavía no hay un registro verificable de intentos. No se puede confirmar si quedan reintentos.";
 }
 const label=el("p","image-retry-status",message);
 label.setAttribute("role","status");
 return label;
}
function openManualPasteDialog(item){
 const dialog=el('dialog','manual-image-dialog');
 const title=el('h3','','Pegar imagen · '+item.name+' (revisión '+item.revision+')');
 const description=el('p','','Copia el original desde Mis imágenes de ChatGPT. Toca la zona de abajo y usa Pegar. También puedes elegir la imagen desde Fotos o Archivos. Tras confirmar, se asociará a esta tendencia en V2 y en la web pública V1.');
 const target=el('div','image-paste-zone','Mantén pulsado aquí y elige «Pegar imagen»');
 target.contentEditable='true';target.setAttribute('role','textbox');target.setAttribute('aria-label','Pegar imagen desde el portapapeles');
 const fileInput=el('input','image-file-picker');fileInput.type='file';fileInput.accept='image/png,image/jpeg,image/webp';
 const preview=el('img','manual-image-preview');preview.alt='Previsualización del original pegado';preview.hidden=true;
 const message=el('p','manual-image-message','');message.setAttribute('role','status');
 const actions=el('div','re-x-actions');
 const cancel=el('button','','Cancelar');cancel.type='button';
 const save=el('button','re-x-submit','Asociar en V2 y V1');save.type='button';save.disabled=true;
 let chosen=null,localURL=null;
 function choose(file){
  if(!file||!['image/png','image/jpeg','image/webp'].includes(file.type)||file.size<10000||file.size>8*1024*1024){
   message.textContent='Necesito el archivo real PNG, JPG o WebP (máximo 8 MB). Si el portapapeles solo trae un enlace, usa Fotos/Archivos.';return;
  }
  chosen=file;save.disabled=false;
  if(localURL)URL.revokeObjectURL(localURL);
  localURL=URL.createObjectURL(file);preview.src=localURL;preview.hidden=false;
  target.textContent='Imagen recibida · '+Math.round(file.size/1024)+' KB';message.textContent='Comprueba la imagen antes de asociarla.';
 }
 target.addEventListener('paste',event=>{
  const files=[...(event.clipboardData?.files||[])];
  for(const entry of event.clipboardData?.items||[]){const file=entry.type.startsWith('image/')?entry.getAsFile():null;if(file)files.push(file)}
  if(files.length){event.preventDefault();choose(files[0])}
 });
 target.addEventListener('input',async()=>{
  const pasted=target.querySelector('img');
  if(!pasted)return;
  const source=pasted.getAttribute('src')||'';
  target.textContent='Comprobando imagen pegada…';
  if(!/^(?:data:image\/(?:png|jpeg|webp);base64,|blob:)/i.test(source)){
   message.textContent='Se ha pegado un enlace, no los bytes de la imagen. Utiliza «Elegir imagen».';return;
  }
  try{const response=await fetch(source);choose(await response.blob())}catch{message.textContent='No se pudieron leer los bytes de la imagen pegada.'}
 });
 fileInput.addEventListener('change',()=>choose(fileInput.files?.[0]));
 cancel.addEventListener('click',()=>dialog.close());
 save.addEventListener('click',async()=>{
  if(!chosen)return;
  if(!window.confirm('¿Asociar la imagen de «'+item.name+'» a su revisión '+item.revision+'? Solo aparecerá en V2 hasta que actives «Mostrar Imagen».'))return;
  save.disabled=true;cancel.disabled=true;message.textContent='Verificando y asociando el original…';
  try{
   const buffer=await chosen.arrayBuffer();
   const sha=[...new Uint8Array(await crypto.subtle.digest('SHA-256',buffer))].map(x=>x.toString(16).padStart(2,'0')).join('');
   const claim=await fetch('/api/manual-image-ticket',{method:'POST',credentials:'same-origin',headers:{'content-type':'application/json','x-ttv2-action':'1'},body:JSON.stringify({trend_id:item.trend_id,revision:item.revision,sha256:sha,mime:chosen.type,bytes:buffer.byteLength})});
   if(!claim.ok)throw Error('La tendencia ha cambiado o no admite imagen (HTTP '+claim.status+'). Actualiza.');
   const ticket=(await claim.json()).ticket;
   // A new manual image is private-to-V2 by default, even when replacing a previously shared image.
   const visibility=await fetch('/api/image-visibility',{method:'POST',credentials:'same-origin',headers:{'content-type':'application/json','x-ttv2-action':'1'},body:JSON.stringify({trend_id:item.trend_id,revision:item.revision,scope:'public',visible:false})});
   if(!visibility.ok)throw Error('No se pudo desactivar la visibilidad pública antes de guardar la imagen.');
   const form=new FormData();form.set('ticket',ticket);form.set('trend_id',item.trend_id);form.set('revision',String(item.revision));form.set('image',new File([buffer],'imagen.'+({'image/png':'png','image/jpeg':'jpg','image/webp':'webp'}[chosen.type]),{type:chosen.type}));
   const upload=await fetch(PUBLIC_SITE+'/api/manual-v2-image',{method:'POST',body:form,credentials:'omit'});
   const done=await upload.json();
   if(!upload.ok||done.image?.sha256!==sha||done.image?.trend_id!==item.trend_id||done.image?.revision!==item.revision)throw Error(done.error||'No se pudo verificar la asociación en V1');
   item.manual_image_url=done.image.image_url;
   state.manualImages=state.manualImages.filter(x=>x.trend_id!==item.trend_id||x.revision!==item.revision);
   state.manualImages.push(done.image);
   item.public_image_visible=false;
   publishNotice('Imagen real asociada a «'+item.name+'» (r'+item.revision+') en V2. Activa «Mostrar Imagen» para verla también en V1 y RSS.');
   dialog.close();render();
  }catch(error){message.textContent='No se completó: '+error.message;save.disabled=false;cancel.disabled=false}
 });
 actions.append(cancel,save);dialog.append(title,description,target,fileInput,preview,message,actions);
 dialog.addEventListener('close',()=>{if(localURL)URL.revokeObjectURL(localURL);dialog.remove()},{once:true});
 document.body.append(dialog);dialog.showModal();target.focus();
}
function publishNotice(message){
 const notice=$("notice");notice.textContent=message;notice.hidden=false;
}
function manualImagePrompt(item){
 if(!/^trv2-[a-f0-9]{24}$/.test(item.trend_id)||!Number.isSafeInteger(item.revision)||item.revision<1)
  throw Error("Identidad editorial no válida. Actualiza la tendencia.");
 const brief=String(item.explanation||"").replace(/\s+/g," ").trim().slice(0,6000);
 if(brief.length<60)throw Error("Todavía no hay una explicación completa para generar el gag.");
 const styles=["cómic europeo editorial con personajes expresivos y dibujo nítido",
  "grabado moderno con volumen, luces y humor narrativo",
  "tinta y acuarela con profundidad, textura y una escena viva",
  "caricatura editorial 3D con iluminación cinematográfica"];
 let seed=0;
 for(const ch of item.trend_id)seed=(seed*31+ch.charCodeAt(0))>>>0;
 const style=styles[seed%styles.length];
 return "TT_V2_IMAGE_MANUAL_V1 "+item.trend_id+"-r"+item.revision+" | "+
  "Usa ImageGen AHORA y genera UNA SOLA imagen GAG original. "+
  "Este es un CHAT NUEVO e independiente: no busques la conversación editorial, no investigues ni reescribas la explicación. "+
  "Tendencia: "+item.name+". Identificador: "+item.trend_id+". Revisión: "+item.revision+". "+
  "TEXTO EDITORIAL YA EXPLICADO (fuente del gag; no lo reescribas): "+brief+". "+
  "DIRECCIÓN VISUAL: "+style+". Aplica el estilo editorial V1: una escena narrativa única, protagonistas, "+
  "acción reconocible, metáfora o exageración visual relacionada con el hecho, profundidad, expresiones y textura. "+
  "Una sola idea que se entienda en 1-2 segundos sin leer texto, acabado profesional, mínimo 1024px de ancho. "+
  "No esquemas, infografías, flechas, conectores, paneles, avatares flotantes, collage ni medallones. "+
  "Cero titulares, hashtags, rótulos, marcas de agua, texto superpuesto, guindillas o símbolos 🌶️. "+
  "En sucesos graves no hagas humor a costa de las víctimas. Si la causa no está confirmada, "+
  "no representes hipótesis como hechos. No publiques en redes ni modifiques GitHub. "+
  "El usuario copiará manualmente la imagen final en «Pegar IA» de la misma tendencia V2.";
}
function showManualImagePrompt(prompt,item){
 const dialog=el("dialog","re-x-dialog");
 const heading=el("h3","","Prompt IA · "+item.name);
 const intro=el("p","","Selecciona y copia este texto. Pégalo en un chat nuevo de ChatGPT y después usa «Pegar IA» en esta ficha.");
 const textarea=el("textarea","re-x-hints");textarea.readOnly=true;textarea.value=prompt;
 textarea.setAttribute("aria-label","Prompt completo para generar imagen IA");
 const actions=el("div","re-x-actions");
 const close=el("button","","Cerrar");close.type="button";
 close.addEventListener("click",()=>dialog.close());
 actions.append(close);dialog.append(heading,intro,textarea,actions);
 dialog.addEventListener("close",()=>dialog.remove(),{once:true});
 document.body.append(dialog);dialog.showModal();textarea.focus();textarea.select();
}
async function copyManualImagePrompt(item){
 const prompt=manualImagePrompt(item);
 try{
  if(!navigator.clipboard?.writeText)throw Error("Sin acceso al portapapeles");
  await navigator.clipboard.writeText(prompt);
  publishNotice("Prompt IA copiado para «"+item.name+"» (r"+item.revision+"). Pégalo en un chat nuevo de ChatGPT y vuelve a «Pegar IA».");
 }catch{
  showManualImagePrompt(prompt,item);
 }
}
function openReXDialog(item,onSubmit){
 const dialog=el("dialog","re-x-dialog");
 const heading=el("h3","","RE-X · "+item.name);
 const intro=el("p","","Escribe qué conversación, publicación, palabra clave o dato quieres que investigue en X. Las pistas se contrastarán; no se darán por ciertas.");
 const textarea=el("textarea","re-x-hints");
 textarea.rows=6;textarea.maxLength=1200;textarea.placeholder="Por ejemplo: se está comentando un vídeo publicado hoy por…; busca también #…";
 textarea.setAttribute("aria-label","Pistas para la investigación en X");
 const privacy=el("small","re-x-privacy","No incluyas datos personales ni confidenciales: las pistas quedarán visibles en el repositorio público del proyecto.");
 const error=el("p","re-x-error","");error.setAttribute("role","alert");
 const buttons=el("div","re-x-actions");
 const cancel=el("button","","Cancelar");cancel.type="button";
 const submit=el("button","re-x-submit","Pedir RE-X");submit.type="button";
 cancel.addEventListener("click",()=>dialog.close());
 submit.addEventListener("click",async()=>{
   const hints=textarea.value.trim();
   if(hints.length<10){error.textContent="Escribe al menos 10 caracteres.";textarea.focus();return}
   submit.disabled=true;cancel.disabled=true;error.textContent="";
   try{await onSubmit(hints);dialog.close()}
   catch(e){error.textContent="No se pudo pedir RE-X: "+e.message;submit.disabled=false;cancel.disabled=false}
 });
 buttons.append(cancel,submit);dialog.append(heading,intro,textarea,privacy,error,buttons);
 dialog.addEventListener("close",()=>dialog.remove(),{once:true});
 document.body.append(dialog);dialog.showModal();textarea.focus();
}
function appendEditorialReButtons(editing,item){
 const re=el("button","publish-action re-explain-action","REI-T");
 re.type="button";
  re.title="REI-T: reiniciar investigación y generación de imagen desde cero";
  re.setAttribute("aria-label","Resetear y elaborar de nuevo "+item.name);
  re.disabled=reRequested(item);
 re.addEventListener("click",async()=>{
  if(re.disabled)return;
   const confirmText="¿Resetear «"+item.name+"» como una tendencia nueva y darle prioridad? " +
     "El chat anterior puede seguir terminando, pero su resultado no reemplazará la nueva revisión. " +
     "La explicación y la imagen anteriores dejarán de mostrarse.";
  if(!window.confirm(confirmText))return;
  re.disabled=true;
  try{
   const response=await fetch("/api/re-explain",{method:"POST",credentials:"same-origin",headers:{"content-type":"application/json","x-ttv2-action":"1"},body:JSON.stringify({trend_id:item.trend_id,revision:item.revision,entered_top30_at:markStamp(item)})});
   if(!response.ok)throw Error("HTTP "+response.status);
   const result=await response.json();
   if(result.queued!==true||result.marked_red!==false)throw Error("No se ha confirmado el reinicio sin marca roja");
   state.reRequests.push({trend_id:item.trend_id,base_revision:item.revision,status:"requested"});
   delete redMarks[item.trend_id];
    re.title="REI-T solicitado; nueva investigación con prioridad";
    publishNotice("REI-T solicitado para «"+item.name+"». Marca roja retirada; se investigará de nuevo en el próximo chat libre.");
   render();
  }catch(error){
   re.disabled=false;
   publishNotice("No se pudo solicitar REI-T para «"+item.name+"»: "+error.message);
  }
 });
 editing.append(re);
 if(item.status==="explicada"&&item.image_incident_available===true&&
    item.image_in_progress!==true&&!imageReady(item)){
  const imageRetry=el("button","publish-action re-image-action","REI-IA");
  imageRetry.type="button";
  imageRetry.title="Reintentar solo la imagen, conservando íntegra la explicación y su revisión";
  imageRetry.setAttribute("aria-label","Reintentar solo la imagen de "+item.name);
  imageRetry.disabled=reRequested(item)||imageRetryRequested(item);
  imageRetry.addEventListener("click",async()=>{
   if(imageRetry.disabled)return;
   imageRetry.disabled=true;
   try{
    const requestRetry=extra=>fetch("/api/trend-image-retry",{method:"POST",credentials:"same-origin",
      headers:{"content-type":"application/json","x-ttv2-action":"1"},
      body:JSON.stringify({trend_id:item.trend_id,revision:item.revision,...extra})});
    let response=await requestRetry({});
    if(response.status===409){
     const detail=await response.clone().json().catch(()=>null);
     if(detail?.error==="image_login_recovery_required"){
      if(!window.confirm("¿Has vuelto a iniciar sesión en el Chrome exclusivo de imágenes? Se solicitará un único intento para esta incidencia.")){imageRetry.disabled=false;return;}
      response=await requestRetry({login_recovered:true,incident_at:detail.incident_at});
     }
    }
    if(!response.ok)throw Error(response.status===409?"La incidencia ya no permite este reintento; actualiza la ficha.":"HTTP "+response.status);
    const result=await response.json();
    item.image_incident_at=result.incident_at;
    state.imageRetryRequests.push({trend_id:item.trend_id,revision:item.revision,incident_at:result.incident_at,requested_at:new Date().toISOString()});
    publishNotice("REI-IA registrado para «"+item.name+"». Imagen en espera; la explicación no cambia.");
    render();
   }catch(error){imageRetry.disabled=false;publishNotice("No se pudo solicitar REI-IA para «"+item.name+"»: "+error.message);}
  });
  editing.append(imageRetry);
  if(imageRetry.disabled)editing.append(el("span","review-state","REI-IA solicitado"));
 }
 const reX=el("button","publish-action re-x-action","RE-X");
 reX.type="button";reX.title="Reevaluar buscando en X con tus pistas";
 reX.setAttribute("aria-label","Investigar de nuevo "+item.name+" en X con pistas");
 reX.disabled=item.re_in_progress===true||reRequested(item);
 reX.addEventListener("click",()=>{
   if(reX.disabled)return;
   openReXDialog(item,async hints=>{
     const response=await fetch("/api/re-explain",{method:"POST",credentials:"same-origin",
       headers:{"content-type":"application/json","x-ttv2-action":"1"},
       body:JSON.stringify({trend_id:item.trend_id,revision:item.revision,
         entered_top30_at:markStamp(item),mode:"x",hints})});
     if(!response.ok)throw Error("HTTP "+response.status);
     state.reRequests.push({trend_id:item.trend_id,base_revision:item.revision,
       status:"requested",mode:"x"});
     publishNotice("RE-X solicitada para «"+item.name+"». Tus pistas se incorporarán al "+(item.status==="en_elaboracion"?"próximo chat, cuando finalice el actual.":"nuevo chat de investigación."));
     render();
   });
 });
 editing.append(reX);
}
function makePublishButtons(card,item){
 if(item.status==="incidencia"){
  const actions=el("div","publish-actions trend-actions");
  const review=el("div","news-action-group news-action-editing");
  review.setAttribute("role","group");review.setAttribute("aria-label","Gestión y reelaboración");
  review.append(el("span","news-action-caption","Gestión y reelaboración"));
  const button=el("button","publish-action re-x-action","RE-X");
  button.type="button";
  button.title="Aportar pistas a X para recuperar la elaboración interrumpida";
  button.setAttribute("aria-label","Aportar pistas RE-X a la incidencia de "+item.name);
  button.disabled=incidentRequested(item);
  button.addEventListener("click",()=>{
   if(button.disabled)return;
   openReXDialog(item,async hints=>{
    const response=await fetch("/api/incident-rex",{method:"POST",credentials:"same-origin",
     headers:{"content-type":"application/json","x-ttv2-action":"1"},
     body:JSON.stringify({trend_id:item.trend_id,revision:item.revision,hints})});
    if(!response.ok)throw Error("HTTP "+response.status);
    state.incidentRequests.push({trend_id:item.trend_id,base_revision:item.revision});
    state.incidentRetryRequests.push({trend_id:item.trend_id,base_revision:item.revision});
     publishNotice("RE-X solicitada para «"+item.name+"». Tus pistas se aplicarán al nuevo intento tras verificar el cierre seguro del anterior.");
    render();
   });
  });
  review.append(button);
  if(button.disabled)review.append(el("span","review-state","Pistas RE-X recibidas · esperando otro intento"));
  const retry=el("button","publish-action re-explain-action","REI-T");
  retry.type="button";
   retry.title="REI-T: reiniciar investigación e imagen, aunque el intento anterior esté interrumpido";
  retry.setAttribute("aria-label","Reintentar la elaboración de "+item.name+" desde cero");
   retry.disabled=incidentRetryRequested(item)||reRequested(item);
  retry.addEventListener("click",async()=>{
   if(retry.disabled)return;
   retry.disabled=true;
   try{
     const response=await fetch("/api/re-explain",{method:"POST",credentials:"same-origin",
     headers:{"content-type":"application/json","x-ttv2-action":"1"},
      body:JSON.stringify({trend_id:item.trend_id,revision:item.revision,
        entered_top30_at:markStamp(item)})});
    if(!response.ok)throw Error("HTTP "+response.status);
     const result=await response.json();
     if(result.queued!==true||result.marked_red!==false)throw Error("No se ha confirmado el reinicio sin marca roja");
     state.reRequests.push({trend_id:item.trend_id,base_revision:item.revision,status:"requested"});
     delete redMarks[item.trend_id];
     publishNotice("REI-T solicitado para «"+item.name+"». Marca roja retirada; una nueva investigación tendrá prioridad sin esperar al chat anterior.");
    render();
   }catch(e){retry.disabled=false;publishNotice("No se pudo solicitar el reintento: "+e.message);}
  });
  review.append(retry);
   if(retry.disabled)review.append(el("span","review-state","REI-T solicitado"));
  actions.append(review);
  card.append(actions);
  return;
 }
 if(item.status==="pendiente"||item.status==="en_elaboracion"){
  const actions=el("div","publish-actions trend-actions");
  const editing=el("div","news-action-group news-action-editing");
  editing.setAttribute("role","group");
  editing.setAttribute("aria-label","Gestión y reelaboración");
  editing.append(el("span","news-action-caption","Gestión y reelaboración"));
  appendEditorialReButtons(editing,item);
  actions.append(editing);
  card.append(actions);
  return;
 }
 if(item.status!=="explicada")return;
 const text=tweetText(item.explanation,item);
 if(text.startsWith("Explicación pendiente"))return;
 const actions=el("div","publish-actions trend-actions");
 const group=(name,label)=>{
  const wrap=el("div","news-action-group news-action-"+name);
  wrap.setAttribute("role","group");wrap.setAttribute("aria-label",label);
  wrap.append(el("span","news-action-caption",label));actions.append(wrap);return wrap;
 };
 const publishing=group("publishing","Publicación");
 const editing=group("editing","Gestión y reelaboración");
 const artwork=group("artwork","Imagen");
 appendEditorialReButtons(editing,item);
 if(imageReady(item)||item.image_suppressed===true){
  const publicToggle=el("label","image-public-toggle");
  const switchInput=el("input");
  switchInput.type="checkbox";
  switchInput.setAttribute("role","switch");
  switchInput.checked=item.image_suppressed!==true&&item.public_image_visible===true;
  switchInput.disabled=item.image_suppressed===true;
  switchInput.setAttribute("aria-label","Mostrar Imagen de "+item.name+" en V1 y RSS");
  const switchText=el("span","image-public-label","Mostrar Imagen");
  publicToggle.title="Apagado por defecto: solo V2. Al activarlo, la foto aparece también en V1 y RSS; los lectores RSS pueden guardar copias.";
  publicToggle.append(switchInput,switchText);
  if(item.image_sensitivity_default===true){
   const warning=el("small","image-sensitive-note","Sensible");
   warning.title="Tema sensible: revisa la imagen antes de distribuirla públicamente en V1 y RSS";
   publicToggle.append(warning);
  }
  switchInput.addEventListener("change",async()=>{
   const visible=switchInput.checked;
   switchInput.disabled=true;
   try{
    const response=await fetch("/api/image-visibility",{method:"POST",credentials:"same-origin",
      headers:{"content-type":"application/json","x-ttv2-action":"1"},
      body:JSON.stringify({trend_id:item.trend_id,revision:item.revision,scope:"public",visible})});
    if(!response.ok)throw Error("HTTP "+response.status);
    item.public_image_visible=visible;
    publishNotice("Imagen de «"+item.name+"»: "+(visible?"visible":"oculta")+" en V1 y RSS. En V2 no cambia. Un lector RSS podría conservar una copia anterior.");
    render();
   }catch(error){
    switchInput.checked=!visible;
    publishNotice("No se guardó la visibilidad pública de la imagen: "+error.message);
   }finally{switchInput.disabled=false;}
  });
  artwork.append(publicToggle);
  const hidden=item.image_suppressed===true;
  const visibility=el("button","publish-action image-visibility-action",hidden?"Restaurar IA":"Quitar IA");
  visibility.type="button";
  visibility.title=hidden?"Volver a mostrar la imagen en V2 y V1":"Ocultar esta imagen IA en V2 y V1 sin borrar el original";
  visibility.setAttribute("aria-label",(hidden?"Restaurar":"Quitar")+" imagen IA de "+item.name+" en las dos webs");
  visibility.addEventListener("click",async()=>{
   if(visibility.disabled)return;
   const message=hidden?"¿Restaurar la imagen IA de «"+item.name+"» en V2 y V1?":
     "¿Quitar la imagen IA de «"+item.name+"» de V2 y V1? La explicación seguirá visible y la imagen original se conservará por si decides restaurarla.";
   if(!window.confirm(message))return;
   visibility.disabled=true;
   try{
    const response=await fetch("/api/image-visibility",{method:"POST",credentials:"same-origin",
     headers:{"content-type":"application/json","x-ttv2-action":"1"},
     body:JSON.stringify({trend_id:item.trend_id,revision:item.revision,scope:"both",hidden:!hidden})});
    if(!response.ok)throw Error("HTTP "+response.status);
    item.image_suppressed=!hidden;
    if(!hidden)item.image_available=false;
    publishNotice((hidden?"Imagen restaurada":"Imagen retirada")+" en V2 y V1 para «"+item.name+"». La versión pública se actualizará con su siguiente consulta.");
    render();
    if(hidden)void refresh();
   }catch(error){
    visibility.disabled=false;
    publishNotice("No se pudo cambiar la imagen: "+error.message);
   }
  });
  artwork.append(visibility);
 }
 const x=el("button","publish-action","P-X");
 x.disabled=!publishableText(text);
 x.type="button";x.title="Preparar la publicación de texto en X";
 x.setAttribute("aria-label","Publicar texto en X para "+item.name);
 x.addEventListener("click",()=>{
  const link="https://twitter.com/intent/tweet?text="+encodeURIComponent(text);
  const opened=window.open(link,"_blank");
  if(opened)opened.opener=null;
  if(!opened)publishNotice("El navegador bloqueó la ventana de X. Permite abrir ventanas emergentes para publicar.");
 });
 publishing.append(x);
 if(!imageReady(item)&&item.image_suppressed!==true){
  const prompt=el('button','publish-action image-prompt-action','Copiar prompt IA');
  prompt.type='button';prompt.title='Copiar el prompt completo para generar un gag en un chat nuevo de ChatGPT';
  prompt.addEventListener('click',()=>{void copyManualImagePrompt(item).catch(error=>publishNotice(error.message))});
  artwork.append(prompt);
  const images=el('a','publish-action image-gpt-action','GPT IMA');
  images.href='https://chatgpt.com/images/';
  images.target='_blank';
  images.rel='noopener noreferrer';
  images.title='Abrir ChatGPT Images. Copia antes el prompt IA si quieres generar el gag de esta tendencia.';
  images.setAttribute('aria-label','Abrir ChatGPT Images para '+item.name);
  artwork.append(images);
  const paste=el('button','publish-action image-paste-action','Pegar IA');
  paste.type='button';paste.title='Pegar el original de Mis imágenes o seleccionarlo desde Fotos/Archivos';
  paste.addEventListener('click',()=>openManualPasteDialog(item));
  artwork.append(paste);
 }
 const pu=el("button","publish-action publication-mark-action","PU");
 pu.type="button";pu.title="Registrar una publicación realizada (contador móvil de 24 h)";
 pu.setAttribute("aria-label","Sumar una publicación de "+item.name+" al contador PU");
 pu.addEventListener("click",async()=>{
  if(pu.disabled)return;
  pu.disabled=true;
  try{
   const event_id=crypto.randomUUID();
   const response=await fetch("/api/publication-count",{method:"POST",credentials:"same-origin",
     headers:{"content-type":"application/json","x-ttv2-action":"1"},
     body:JSON.stringify({event_id,trend_id:item.trend_id,revision:item.revision,entered_top30_at:markStamp(item)})});
   if(!response.ok)throw Error("HTTP "+response.status);
   const data=await response.json();
   if(!Number.isSafeInteger(data.count)||!Array.isArray(data.events))throw Error("Respuesta de PU no válida");
   if(data.marked_red!==true)throw Error("El servidor no ha confirmado la marca roja");
   state.publications=data;renderPublications();updateTopicIcons();
   redMarks[item.trend_id]=data.marked_at||markStamp(item);
   card.classList.add("marked-red");
   const redButton=card.querySelector(".red-toggle");
   if(redButton){
    redButton.setAttribute("aria-pressed","true");
    redButton.setAttribute("aria-label","Quitar marca roja de "+item.name);
    redButton.title="Quitar marca roja";
   }
   updateTop30WithoutRCounter();
   applyTrendRedFilter();
   publishNotice("PU registrada y marcada en rojo para «"+item.name+"». Últimas 24 h: "+data.count+".");
  }catch(error){publishNotice("No se pudo registrar PU para «"+item.name+"»: "+error.message)}
  finally{pu.disabled=false;}
 });
 publishing.append(pu);
 if(imageReady(item)){
  const withImage=el("button","publish-action publish-with-image","P-IA");
  withImage.disabled=!publishableText(text);
  withImage.type="button";withImage.title="Compartir en X con la imagen IA original";
  withImage.setAttribute("aria-label","Preparar publicación con imagen IA para "+item.name);
  withImage.addEventListener("click",async()=>{
   if(withImage.disabled)return;
   withImage.disabled=true;
   // Opening before any await avoids the pop-up blocker on desktop.
   const composer=typeof navigator.share!=="function"?window.open("about:blank","_blank"):null;
   if(composer)composer.opener=null;
   try{
    const endpoint=item.manual_image_url||"/api/image/"+encodeURIComponent(item.trend_id)+"?revision="+item.revision;
    const res=await fetch(endpoint,{credentials:"same-origin",cache:"no-store"});
    if(!res.ok)throw Error("Imagen no disponible (HTTP "+res.status+")");
    const blob=await res.blob();
    if(!["image/png","image/jpeg","image/webp"].includes(blob.type))throw Error("Formato de imagen no válido");
    const ext={"image/png":"png","image/jpeg":"jpg","image/webp":"webp"}[blob.type];
    const file=new File([blob],item.trend_id+"-r"+item.revision+"."+ext,{type:blob.type});
    if(navigator.canShare?.({files:[file]})&&navigator.share){
     await navigator.share({text,files:[file]});
    }else{
     // X intents cannot attach an image. Download the original for manual
     // attachment, then prepare the exact text in X's composer.
     const anchor=document.createElement("a");
     const local=URL.createObjectURL(blob);
     anchor.href=local;anchor.download=file.name;document.body.append(anchor);anchor.click();anchor.remove();
     setTimeout(()=>URL.revokeObjectURL(local),60000);
     const link="https://twitter.com/intent/tweet?text="+encodeURIComponent(text);
     if(composer)composer.location.replace(link);
     const opened=composer||window.open(link,"_blank");
     if(opened)opened.opener=null;
     publishNotice(opened?"Imagen descargada. Adjunta el archivo en X antes de confirmar la publicación.":
       "Imagen descargada. Abre X y adjunta el archivo; el navegador bloqueó la ventana de X.");
    }
   }catch(error){
    if(composer)composer.close();
    if(error.name!=="AbortError")publishNotice("P-IA: "+error.message);
   }finally{withImage.disabled=false}
  });
  publishing.append(withImage);
 }
 card.append(actions);
}
function addDelayControls(card,item){
 if(state.delayEnabled!==true||isMarked(item)||item.status==="desestimada")return;
 const delay=item.delay;
 const group=el("div","news-action-group news-action-editing");
 group.append(el("span","news-action-caption","Actualización diferida"));
 const submit=async(action,until)=>{
  const response=await fetch("/api/trend-delay",{method:"POST",credentials:"same-origin",headers:{"content-type":"application/json","x-ttv2-action":"1"},body:JSON.stringify({trend_id:item.trend_id,revision:item.revision,entered_top30_at:markStamp(item),action,request_id:delay?.request_id,until})});
  const result=await response.json();
  if(!response.ok||result.trend_id!==item.trend_id||result.base_revision!==item.revision||result.state!==({set:"WAITING",cancel:"CANCELLED",finish:"DUE"})[action])throw Error("No se pudo confirmar DELAY: "+(result.error||response.status));
  await refresh();
 };
 if(delay?.state==="DUE"){group.append(el("span","review-state","DELAY finalizado · nueva investigación pendiente"));card.append(group);return;}
 const schedule=el("button","publish-action",delay?"Cambiar hora":"DELAY");schedule.type="button";
 schedule.disabled=item.status==="en_elaboracion"||item.re_in_progress===true||item.image_in_progress===true;
 schedule.addEventListener("click",()=>{
  const dialog=el("dialog","publish-dialog"),heading=el("h3","","DELAY · "+item.name);
  const label=el("label","","Actualizar a las (hora local del dispositivo)");
  const input=el("input");input.type="datetime-local";input.required=true;
  const initial=new Date(delay?.until||Date.now()+3600000);
  input.value=new Date(initial.getTime()-initial.getTimezoneOffset()*60000).toISOString().slice(0,16);
  label.append(input);
  const message=el("p","review-state","Conserva la explicación y la imagen. Se investigarán de nuevo las novedades a la hora indicada.");
  const cancel=el("button","publish-action","Cerrar"),save=el("button","publish-action","Guardar DELAY");
  cancel.type=save.type="button";cancel.addEventListener("click",()=>dialog.close());
  save.addEventListener("click",async()=>{const t=new Date(input.value);if(!Number.isFinite(t.getTime())||t.getTime()<=Date.now()){message.textContent="Indica una fecha y hora futuras.";return;}save.disabled=true;try{await submit("set",t.toISOString());dialog.close();}catch(e){message.textContent=e.message;save.disabled=false;}});
  dialog.append(heading,label,message,cancel,save);dialog.addEventListener("close",()=>dialog.remove(),{once:true});document.body.append(dialog);dialog.showModal();
 });
 group.append(schedule);
 if(delay?.state==="WAITING"){
  group.append(el("span","review-state","DELAY hasta "+spanishStamp(delay.until)));
  for(const [action,label] of [["cancel","Cancelar DELAY"],["finish","Finalizar DELAY"]]){
   const b=el("button","publish-action",label);b.type="button";
   b.addEventListener("click",async()=>{b.disabled=true;try{await submit(action);}catch(e){publishNotice(e.message);b.disabled=false;}});group.append(b);
  }
 }
 card.append(group);
}
function render(){
 const reconnectStatus=$("chatgpt-reconnect-status");
 if(reconnectStatus){const warning=state.items.some(item=>item.editorial_failure?.code==="chat_not_ready");reconnectStatus.hidden=!warning;reconnectStatus.textContent=warning?"Último fallo de acceso a ChatGPT: comprueba la sesión del PC.":"";}
 const root=$("results");root.replaceChildren();
 for(const item of state.items){
  const delayed=["WAITING","DUE"].includes(item.delay?.state);
  const prior=item.delay_previous;
  const reset=!delayed&&reResetPending(item)&&!prior;
  const imagePending=!reset&&!imageReady(item)&&imageRetryRequested(item);
  const card=el("details","trend");
  card.dataset.trendId=item.trend_id;
  card.classList.toggle("marked-red",isMarked(item));
  card.open=state.open===item.trend_id;
  card.addEventListener("toggle",()=>{
   if(card.open){
    state.open=item.trend_id;
    for(const other of root.querySelectorAll("details.trend"))if(other!==card&&other.open)other.open=false;
   }else if(state.open===item.trend_id)state.open=null;
  });
  const head=el("summary","trend-head");
  const icon=el("span","status-icon "+(reset?"pendiente":item.status),"●");
  icon.setAttribute("aria-label",reset?"Nueva explicación pendiente":({explicada:"Explicada",pendiente:"Pendiente",en_elaboracion:"En elaboración",incidencia:"Incidencia",desestimada:"Desestimada"})[item.status]||"Estado desconocido");
  icon.title=icon.getAttribute("aria-label");
  const title=el("span","title-details");
  title.append(el("strong","name",item.name));
  const failure=!reset&&item.editorial_failure;
  if(failure&&typeof failure.label==="string"){
   const warning=el("span","editorial-failure-flag","⚠ Último fallo: "+failure.label);
   warning.title=failure.guidance||"Incidencia editorial";
   title.append(warning);
  }
  if(delayed)title.append(el("span","review-state",item.delay.state==="WAITING"?"DELAY hasta "+spanishStamp(item.delay.until):"DELAY · actualizando"));
  else if(prior&&item.status!=="explicada")title.append(el("span","review-state","Actualizando · explicación anterior conservada"));
  if(reset){
   const note=el("span","review-state",item.automatic_reexplanation?"Reelaboración automática · explicación anterior de más de 48 horas":item.re_in_progress?"En revisión · nueva explicación en preparación":"REI-T solicitada · reinicio pendiente");
   note.setAttribute("role","status");
   title.append(note);
  }
  const entered=top30Since(item);
  if(entered)title.append(entered);
  const previousTime=previousExplanationTime(item);
  if(previousTime)title.append(previousTime);
  const time=reset?null:explanationTime(item);
  if(time)title.append(time);
  const age=reset?null:explanationAgeIndicator(item);
  if(age)title.append(age);
  const controls=el("span","trend-head-controls");
  const statusRow=el("span","trend-status-row");
  const actionRow=el("span","trend-action-row");
  const imageRow=el("span","trend-image-row");
  statusRow.append(movementIndicator({...item,_rankingMeta:state}),icon);
  controls.append(statusRow,actionRow,imageRow);
  head.append(el("span","rank","T"+item.rank),title,controls);
  card.append(head);
  const flag=el("button","red-toggle","R");
  flag.type="button";
  flag.setAttribute("aria-pressed",String(isMarked(item)));
  flag.setAttribute("aria-label",isMarked(item)?"Quitar marca roja de "+item.name:"Marcar en rojo "+item.name);
  flag.title=isMarked(item)?"Quitar marca roja":"Marcar en rojo";
  // The R must live inside <summary>: closed <details> hide other children.
  // Cancel summary's default click action so R never expands/collapses the card.
  flag.addEventListener("click",event=>{
   event.preventDefault();
   event.stopPropagation();
   void toggleRedMark(item,card,flag);
  });
  actionRow.append(flag);
  // Acción independiente del estado editorial: no envía ni publica nada.
  const busX=el("a","bus-x-link","BUS-X");
  busX.href="https://x.com/search?q="+encodeURIComponent(item.name)+"&f=live";
  busX.target="_blank";
  busX.rel="noopener noreferrer";
  busX.title="Buscar «"+item.name+"» en X (publicaciones recientes)";
  busX.setAttribute("aria-label",busX.title);
  busX.addEventListener("click",event=>event.stopPropagation());
  actionRow.append(busX);
  if(!reset&&item.status==="explicada"&&item.image_in_progress===true
     &&!imageReady(item)&&item.image_suppressed!==true){
   const generating=el("span","image-working-icon","▧");
   generating.title="Imagen IA en elaboración";
   generating.setAttribute("aria-label",generating.title);
   generating.setAttribute("role","img");
   imageRow.append(generating);
  }
  if(imagePending&&item.image_in_progress!==true){
   const queued=el("span","image-working-icon image-queued-icon","◷");
   queued.title="REI-IA solicitado · imagen en espera";
   queued.setAttribute("aria-label",queued.title);
   queued.setAttribute("role","status");
   imageRow.append(queued);
  }
  if(!reset&&(imageReady(item)||item.image_suppressed===true)){
   const photo=el("span","image-ready-icon","▣");
   photo.title=item.image_suppressed===true?"Imagen IA conservada pero retirada de las dos webs":"Imagen IA asociada a esta revisión";
   photo.setAttribute("aria-label",photo.title);
   imageRow.append(photo);
   if(item.image_suppressed===true||item.public_image_visible!==true){
    const hidden=el("span","image-ready-icon image-public-hidden-icon","▣");
    hidden.append(el("span","image-hidden-x","×"));
    hidden.title=item.image_suppressed===true?"Imagen IA retirada de V1 y V2":"Imagen IA oculta en V1; sigue disponible en V2";
    hidden.setAttribute("aria-label",hidden.title);
    imageRow.append(hidden);
   }
  }
  const body=el("div","explanation",reset?(item.status==="explicada"?"Revisión editorial solicitada. Se preparará una nueva explicación e imagen.":item.status==="en_elaboracion"?"REI-T solicitada. El chat actual continúa; el próximo usará la nueva solicitud.":"REI-T solicitada. La nueva investigación está pendiente."):item.status==="explicada"?explanationText(item.explanation,item):({en_elaboracion:"En elaboración.",incidencia:"Incidencia en la elaboración.",desestimada:"Desestimada."})[item.status]||"Explicación pendiente.");
  card.append(body);
  if(prior&&item.status!=="explicada"&&prior.explanation){
   card.append(el("p","review-state","Explicación anterior (hasta confirmar la actualización)"));
   card.append(el("div","explanation",explanationText(prior.explanation,{...item,revision:prior.revision})));
  }
  if(prior?.image_available&&!imageReady(item)){
   const old=el("img","trend-generated-image");old.src="/api/image/"+encodeURIComponent(item.trend_id)+"?revision="+prior.revision;
   old.alt="Imagen anterior · revisión "+prior.revision;old.loading="lazy";old.onerror=()=>old.remove();
   card.append(el("p","review-state","Imagen de la revisión anterior"),old);
  }
  if(failure&&typeof failure.guidance==="string"){
   const diagnostic=el("p","editorial-failure-detail",failure.guidance);
   diagnostic.setAttribute("role","status");
   card.append(diagnostic);
  }
  if(!reset){const hint=imageRetryHint(item);if(hint)card.append(hint);}
  if(!reset&&!imagePending&&!imageReady(item)&&item.image_suppressed!==true&&item.image_in_progress!==true)
   TTImageIncidents.attach({card,head:imageRow,project:"ttendencias-v2",id:item.trend_id,revision:item.revision,available:item.image_incident_available===true});
  if(!delayed&&(!reset||item.status!=="explicada"))makePublishButtons(card,item);
  if(!reset)attachGeneratedImage(card,item);
  addDelayControls(card,item);
  root.append(card);
 }
 updateTopicIcons();
 updateTop30WithoutRCounter();
 applyTrendRedFilter();
}
async function refreshTrendsBadgeOnly(){
 // The Noticias page intentionally skips the trend renderer. Fetch just the
 // Top 30 and persisted R marks to keep its shared navigation badge accurate.
 const response=await fetch(BASE+"web-top30.json?v="+Date.now(),{cache:"no-store",credentials:"same-origin"});
 if(!response.ok)throw Error("Top 30 no disponible para contador");
 const data=valid(await response.json());
 await loadSharedMarks();
 state.items=data.items.slice().sort((a,b)=>a.rank-b.rank);
 updateTop30WithoutRCounter();
}
// Keep a completed result for the same stay and revision when an upstream
// cache briefly returns a pre-completion projection. Never override owner
// reset, incident, image-retry or visibility controls, or a new revision.
function stabilizeTrendRows(previous,incoming,{re=[],incident=[],incidentRetry=[],imageRetry=[]}={}){
 const byId=new Map(previous.map(row=>[row.trend_id,row]));
 const matching=(requests,row,field)=>requests.some(x=>x.trend_id===row.trend_id&&x[field]===row.revision);
 return incoming.map(row=>{
  const old=byId.get(row.trend_id);
  if(!old||old.revision!==row.revision||!row.entered_top30_at||old.entered_top30_at!==row.entered_top30_at)return row;
  if(row.re_in_progress===true||old.re_in_progress===true||matching(re,row,"base_revision")||
     matching(incident,row,"base_revision")||matching(incidentRetry,row,"base_revision"))return row;
  const oldComplete=old.status==="explicada"&&typeof old.explanation==="string"&&old.explanation.trim()&&Number.isFinite(Date.parse(old.captured_at));
  if(!oldComplete)return row;
  let next=row;
  if(["pendiente","en_elaboracion"].includes(row.status)&&!row.explanation&&
     (!row.captured_at||Date.parse(row.captured_at)<Date.parse(old.captured_at))){
   next={...row,status:old.status,status_label:old.status_label,editorial_status:old.editorial_status,
    explanation:old.explanation,captured_at:old.captured_at,cause_status:old.cause_status,
    pending_editorial_review:old.pending_editorial_review,editorial_failure:old.editorial_failure,
    previous_explained_at:old.previous_explained_at,chat_url:old.chat_url};
  }
  if(next.status==="explicada"&&next.captured_at===old.captured_at&&old.image_available===true&&
     next.image_available!==true&&old.image_suppressed!==true&&next.image_suppressed!==true&&
     next.image_incident_available!==true&&!matching(imageRetry,next,"revision")&&
     (next.image_in_progress===true||["unknown","pending","generating"].includes(next.image_retry?.state))){
   next={...next,image_available:true,image_in_progress:false,image_retry:old.image_retry};
  }
  return next;
 });
}
async function refresh(){
 if(new URLSearchParams(location.search).get("view")==="noticias")return;
 if(refreshing)return;
 const button=$("refresh");refreshing=true;button.disabled=true;button.classList.add("loading-refresh");
 try{
  const controller=new AbortController();
  const timer=setTimeout(()=>controller.abort(),15000);
  let response;
  try{response=await fetch(BASE+"web-top30.json?v="+Date.now(),{cache:"no-store",signal:controller.signal})}
  finally{clearTimeout(timer)}
  if(!response.ok)throw Error("HTTP "+response.status);
  const data=valid(await response.json());
  const previousItems=state.items;
  const incomingItems=data.items.slice().sort((a,b)=>a.rank-b.rank);
  state.captured=data.captured_at;
  state.delayEnabled=data.delay_enabled===true;
  state.rankingUnchanged=data.ranking_unchanged===true;
  state.rankingChangeAt=typeof data.ranking_change_at==="string"?data.ranking_change_at:null;
  await loadSharedMarks();
  let controlsVerified=true;
  try{await loadReRequests()}catch{state.reRequests=[];controlsVerified=false}
  try{await loadIncidentRequests()}catch{state.incidentRequests=[];controlsVerified=false}
  try{await loadIncidentRetryRequests()}catch{state.incidentRetryRequests=[];controlsVerified=false}
  try{await loadImageRetryRequests()}catch{state.imageRetryRequests=[];controlsVerified=false}
  state.items=controlsVerified?stabilizeTrendRows(previousItems,incomingItems,{re:state.reRequests,incident:state.incidentRequests,incidentRetry:state.incidentRetryRequests,imageRetry:state.imageRetryRequests}):incomingItems;
  if(state.open&&!state.items.some(item=>item.trend_id===state.open))state.open=null;
  try{await loadPublications()}catch{$("publication-summary").textContent="PU · — / 24 h"}
  if(!newsViewMode)try{await loadNewsAfterRedCounter()}catch{}
  try{await loadManualImages()}catch{}
  applyManualImages();
  render();
  $("notice").hidden=true;
  button.title="Actualizar tendencias · última consulta "+new Intl.DateTimeFormat("es-ES",{hour:"2-digit",minute:"2-digit",timeZone:"Europe/Madrid"}).format(new Date());
 }catch(error){
  $("notice").textContent="No se pudieron actualizar las tendencias. "+error.message;
  $("notice").hidden=false;
  if(!state.items.length)$("results").replaceChildren(el("p","loading","Sin datos disponibles."));
 }finally{refreshing=false;button.disabled=false;button.classList.remove("loading-refresh")}
}
$("refresh").addEventListener("click",()=>{newsCounterCheckedAt=0;});
$("refresh").addEventListener("click",refresh);
$("publication-summary").addEventListener("click",()=>{$("publication-dialog").showModal();void loadPublications().catch(()=>{})});
addEventListener("ttv2:publication-recorded",()=>void loadPublications().catch(()=>{}));
$("publication-close").addEventListener("click",()=>$("publication-dialog").close());
$("chatgpt-reconnect")?.addEventListener("click",()=>{
 const windows=/Windows/i.test(navigator.userAgent);
 $("chatgpt-reconnect-windows").hidden=!windows;
 $("chatgpt-reconnect-mobile").hidden=windows;
 $("chatgpt-reconnect-dialog").showModal();
});
$("chatgpt-reconnect-close")?.addEventListener("click",()=>$("chatgpt-reconnect-dialog").close());
refresh();
if(newsViewMode){
 updateTop30WithoutRCounter();
 void refreshTrendsBadgeOnly().catch(()=>{});
 $("publication-summary").textContent="PUB · — / 24 h";
 const note=$("publication-dialog").querySelector("p");
 if(note)note.textContent="Solo cuenta PUB (publicación manual confirmada). Quitar pasa a Archivo sin contar. Los PU anteriores se conservan durante 24 horas. Ninguna acción publica automáticamente.";
 void loadPublications().catch(()=>{$("publication-summary").textContent="PUB · — / 24 h"});
}
setInterval(()=>{if(!document.hidden){if(newsViewMode)void refreshTrendsBadgeOnly().catch(()=>{});else refresh()}},90000);
document.addEventListener("visibilitychange",()=>{if(newsViewMode&&!document.hidden)void refreshTrendsBadgeOnly().catch(()=>{})});
setInterval(()=>{if(!document.hidden)void loadPublications().catch(()=>{})},60000);


