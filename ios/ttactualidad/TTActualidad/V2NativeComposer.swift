import Foundation
import JavaScriptCore

// Exact pure editorial formatter from V2 web-source/app.js.
// No DOM, network, credentials or injected executable input; all arguments are data.
enum V2NativeComposer {
    static func display(_ item: V2TrendRecord) -> String {
        compose(item) ?? "Explicación capturada; formato editorial pendiente de adaptar."
    }

    static func post(_ item: V2TrendRecord) -> String? {
        guard let text = compose(item),
              !text.hasPrefix("Explicación pendiente"),
              !text.hasPrefix("Explicación capturada"),
              let link = V2TrendXDraft.permalink(for: item.id),
              text.hasSuffix(link) else { return nil }
        return text
    }

    private static func compose(_ item: V2TrendRecord) -> String? {
        guard V2TrendFeed.validID(item.id), let context = JSContext() else { return nil }
        context.evaluateScript(formatter)
        guard context.exception == nil,
              let value = context.objectForKeyedSubscript("explanationText")?.call(withArguments: [
                  item.explanation,
                  ["trend_id": item.id, "rank": item.rank, "name": item.name, "cause_status": item.causeStatus ?? ""] as [String: Any]
              ]), context.exception == nil, value.isString else { return nil }
        return value.toString()
    }

    private static let formatter = #"""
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
  .replace(/([^\n])\s+(?=(?:Qu[eé] ha ocurrido|Qu[eé] sabemos|Fuentes consultadas|Fuentes verificadas|Fuentes HTTPS|Lo que se sabe|Contexto y fuentes)\s+(?:[A-ZÁÉÍÓÚÑ#]|https?:\/\/))/gu,"$1\n\n");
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
   if(/^(?:\s*¿?Por qu[eé] es tendencia\??|(?:¿?Qu[eé] ha ocurrido\??)|Qu[eé] sabemos|Lo que se sabe|Lo que no sabemos|Causa de la tendencia|Explicaci[oó]n principal|Explicaci[oó]n period[ií]stica|Contraste cronol[oó]gico|Fuentes verificadas|Fuentes consultadas|Fuentes HTTPS|Fuentes verificables|Fuentes y contraste|Control editorial|Conclusi[oó]n|Resultado(?: editorial| de la prueba)?|Presencia de la tendencia|L[ií]mite:|La causa est[aá]|La coincidencia temporal|Verificaci[oó]n|Referencias|Notas de cautela|Contexto y fuentes|Cronolog[ií]a|Justificaci[oó]n|Contexto adicional)/i.test(line))break;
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
function explanationText(raw,item){
 // V2 is the X composer: the displayed copy is exactly what both X actions use.
 // The full original dossier remains in the source for the long-form V1 flow.
 return tweetText(raw,item);
}
"""#
}
