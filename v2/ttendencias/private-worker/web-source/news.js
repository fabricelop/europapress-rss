"use strict";
(()=>{
 const active=new URLSearchParams(location.search).get("view")==="noticias";
 const $=id=>document.getElementById(id);
 $("nav-news").setAttribute("aria-current",active?"page":"false");
 $("nav-trends").setAttribute("aria-current",active?"false":"page");
 if(!active)return;
 document.title="TT · Noticias";
 document.body.classList.add("news-view");
 $("results").hidden=true;
 $("news-panel").hidden=false;
 $("publication-summary").hidden=false;
 $("publication-summary").textContent="PU · — / 24 h";
 $("radar-time").textContent="Noticias · cargando…";
 $("refresh").title="Actualizar noticias";
 const initial=new URLSearchParams(location.search);
 const state={query:(initial.get("q")||"").slice(0,100),page:1,withoutR:false,loading:false,controller:null,focus:null};
 $("news-search").value=state.query;
 const node=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=String(text);return n;};
 const date=value=>{const d=new Date(value);return Number.isFinite(d.getTime())?new Intl.DateTimeFormat("es-ES",{timeZone:"Europe/Madrid",day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"}).format(d):"Sin fecha";};
 const filter=$("news-filters");filter.replaceChildren(node("span","news-meta","Noticias del radar verificadas"));
 const publicSite="https://ttactualidad.rainyraven22.chatgpt.site/";
 // Validated API records expose per-news Site permalinks. For cached records
 // the same stable BOL ID deterministically identifies its permanent route.
 // item.url is a source article, not a TTActualidad Site URL.
 const publicationUrl=item=>{
  if(item.origin!=="trend_hourly")return publicSite;
  const expected=publicSite+"noticias/"+item.id;
  return item.permalink===expected?item.permalink:expected;
 };
 const bolImageUrl=item=>"/api/news-master-image/"+encodeURIComponent(item.id);
 const errorText={bol_order_stale:"La noticia cambió. Actualiza la lista.",bol_order_already_active_or_blocked:"La noticia tiene una orden pendiente o está bloqueada.",news_suppressed:"Esta noticia ya está suprimida.",news_already_published:"La noticia ya se ha registrado como publicada.",news_changed:"El registro ha cambiado. Actualiza la lista.",news_not_current:"La noticia ya no figura en la lista maestra.",method_not_allowed:"El servidor ha rechazado la solicitud de seguridad.",news_master_action_unavailable:"No se ha podido guardar el cambio. Inténtalo de nuevo."};
 async function action(item,choice){
  const question=choice==="rewrite"?"¿Rehacer esta noticia? Seguirá visible hasta que BOL compruebe la nueva redacción.":choice==="defer"?"¿Aplazar esta noticia? Se ocultará hasta que un BOL posterior verifique su actualización.":choice==="suppress"?"¿Suprimir esta noticia de V1 y V2?":"¿Confirmas que ya has publicado esta noticia en X? Se sumará al contador de 24 horas y quedará marcada en rojo.";
  if(!confirm(question))return;
  try{
   const response=await fetch("/api/news-master-action",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","x-ttv2-action":"1"},body:JSON.stringify({id:item.id,action:choice,...(["rewrite","defer"].includes(choice)?{verified_at:item.verified_at}:{})})});
   const result=await response.json();
   if(!response.ok)throw Error(errorText[result.error]||"No se pudo registrar la acción.");
   $("news-error").hidden=true;
   await refreshNews();
   if(choice==="published")void refreshPublications();
  }catch(error){$("news-error").textContent=error.message;$("news-error").hidden=false;}
 }
 async function refreshPublications(){
  try{const r=await fetch("/api/news-master-publications",{credentials:"same-origin",cache:"no-store"});if(!r.ok)return;
   const data=await r.json();if(Number.isSafeInteger(data.count))$("publication-summary").textContent="PU · "+data.count+" / 24 h";
  }catch{}
 }
 function renderRadarHealth(data){
  const banner=$("radar-time"),h=data.radar_health;
  banner.replaceChildren(node("span","","Último barrido · "+date(data.observed_at)));
  if(!h||h.state==="UNKNOWN"){
   banner.append(node("span","news-meta"," · Cobertura no disponible"));
  }else{
   const detail=node("details","news-derived-details");
   const coverage=h.state==="COMPLETE"?"Completa":h.state==="PARTIAL"?"Parcial":"Degradada";
   detail.append(node("summary","news-derived-open","Radar · "+h.general_ok+"/"+h.general_total+" medios · "+h.families_ok+"/"+h.families_total+" familias · "+coverage));
   const states={ok:"OK",degraded:"Degradada",failed:"Error",not_checked:"Sin comprobar"};
   detail.append(node("p","news-meta","Cobertura del último barrido (no implica verificación de cada noticia). Fuentes totales: "+h.sources_ok+"/"+h.sources_total+". Mínimo saludable: "+h.minimum_general_sources+" medios generalistas."));
   for(const source of h.sources||[]){
    detail.append(node("div","news-meta",source.name+" · "+(states[source.state]||"Sin comprobar")+(source.fallback?" · vía alternativa":"")));
   }
   banner.append(detail);
  }
  if(h?.freshness==="DELAYED"||h?.freshness==="STALE"){
   banner.append(node("span","news-meta"," · "+(h.freshness==="STALE"?"Radar desactualizado":"Radar con retraso")+" ("+h.age_minutes+" min)"));
  }else if(!h||h.freshness==="UNKNOWN"){
   banner.append(node("span","news-meta"," · Frescura no comprobada"));
  }
 }
 function render(data){
  renderRadarHealth(data);
  if(Number.isSafeInteger(data.unmarked_since_last_red))dispatchEvent(new CustomEvent("ttv2:news-master-refreshed",{detail:{count:data.unmarked_since_last_red}}));
  const list=$("news-list");list.replaceChildren();
  if(data.related_state==="UNAVAILABLE")list.append(node("p","news-meta","Relaciones temporalmente no disponibles."));
  $("news-count").textContent=data.total+" "+(data.total===1?"noticia":"noticias")+(state.query?" · coincidencias":"")+(state.withoutR?" · sin R":"");
  if(!data.items.length)list.append(node("p","news-empty",state.withoutR?(state.query?"No hay coincidencias sin marca roja.":"No hay noticias sin marca roja."):(state.query?"No hay coincidencias.":"Todavía no hay noticias que cumplan el filtro de fuentes.")));
  for(const item of data.items){
   const card=node("article","news-card");const summary=node("div","news-card-head");
   if(item.marked_red)card.classList.add("marked-red");
   const inv=item.origin!=="trend_hourly"?item.radar_inv:null;
   const research=inv?.result&&!inv.result.stale?inv.result:null;
   const heading=node("span","news-title-wrap");heading.append(node("strong","news-title",research?.title||item.title));
   const arrival=node("span","news-meta",(item.arrival_source==="feed_commit"?"Llegada a V2 · ":"Fecha registrada · ")+date(item.arrived_at||item.verified_at));
   arrival.title="Verificada · "+date(item.verified_at)+(item.arrival_source==="feed_commit"?"":" (fecha de llegada histórica no registrada)");
   heading.append(arrival);
   if(item.origin==="trend_hourly")heading.append(node("span","news-derived-label","Boletín de tendencias"));
   if(item.marked_red)heading.append(node("span","news-marked-label","🔴 Marcada"));
   summary.append(heading);
   card.append(summary);
   card.dataset.newsId=item.id;
   card.dataset.newsVerifiedAt=item.verified_at;
   if(Array.isArray(item.related)&&item.related.length){
    const related=node("details","news-derived-details");
    related.append(node("summary","news-derived-open","Posiblemente relacionada · "+item.related_count));
    for(const other of item.related.slice(0,5)){
     if(!/^ttn2-[a-f0-9]{24}$/.test(other.id||"")||!["BOL","RADAR"].includes(other.kind)||typeof other.verified_at!=="string")continue;
     const link=node("button","publish-action",(other.kind==="BOL"?"BOL":"Radar")+" · "+other.title+(other.published?" · PU":""));
     link.type="button";link.title="Abrir ficha relacionada; coincidencia no confirmada";
     link.style.whiteSpace="normal";link.style.textAlign="left";
     link.addEventListener("click",()=>{
      const current=Array.from(list.children).find(c=>c.dataset.newsId===other.id&&c.dataset.newsVerifiedAt===other.verified_at);
      if(current){current.scrollIntoView({block:"start"});return;}
      state.query="";state.withoutR=false;state.page=1;state.focus={id:other.id,at:other.verified_at};
      $("news-search").value="";
      const filter=$("red-filter");
      if(filter){filter.setAttribute("aria-pressed","false");filter.textContent="Solo sin R";filter.title="Mostrar únicamente noticias sin marca roja";}
      list.classList.remove("without-r");
      void refreshNews();
     });
     related.append(link);
    }
    if(item.related_count>5)related.append(node("span","news-meta","Se muestran cinco coincidencias posibles."));
    card.append(related);
   }
   if(item.origin==="trend_hourly"){
    card.append(node("p","news-derived-summary",item.summary));
    const details=node("details","news-derived-details");
    details.append(node("summary","news-derived-open","Leer noticia completa"));
    details.append(node("div","news-derived-article",item.body));
    const sources=node("div","news-derived-sources");sources.append(node("strong","","Fuentes contrastadas"));
    for(const source of item.sources||[]){
     const link=node("a","news-derived-source",source.source+" · "+source.title);
     link.href=source.url;link.target="_blank";link.rel="noopener noreferrer";sources.append(link);
    }
    details.append(sources);
    if(item.image_url){
     const image=node("img","news-derived-image");image.src=bolImageUrl(item);
     image.loading="lazy";image.alt="Imagen existente de una tendencia relacionada";
     image.onerror=()=>image.remove();details.append(image);
    }
    card.append(details);
   }
   if(inv?.result){
    const r=inv.result;
    card.append(node("p","news-derived-summary",r.summary));
    const details=node("details","news-derived-details");
    details.append(node("summary","news-derived-open",r.stale?"Investigación anterior (fuente actualizada)":"Leer investigación INV"));
    details.append(node("div","news-derived-article",r.body));
    const sources=node("div","news-derived-sources");sources.append(node("strong","","Fuentes de la investigación"));
    for(const source of r.source_evidence||[]){
     const link=node("a","news-derived-source",source.publisher+" · "+source.title);
     link.href=source.url;link.target="_blank";link.rel="noopener noreferrer";sources.append(link);
    }
    details.append(sources);card.append(details);
   }
   const controls=node("div","news-actions");
   const remove=node("button","publish-action","SUPRIMIR");remove.type="button";remove.addEventListener("click",()=>void action(item,"suppress"));
   const red=node("button","publish-action news-red-mark",item.marked_red?"R 🔴":"R");
   red.type="button";red.title=item.marked_red?"Quitar marca roja":"Marcar esta noticia en rojo";
   red.setAttribute("aria-pressed",String(item.marked_red));
   if(item.marked_red){red.style.background="#8e2435";red.style.color="#fff";red.style.borderColor="#a92f44";}
   red.addEventListener("click",async()=>{
    red.disabled=true;
    try{const response=await fetch("/api/news-master-action",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","x-ttv2-action":"1"},body:JSON.stringify({id:item.id,action:"red",value:!item.marked_red})});
     const result=await response.json();
     if(!response.ok)throw Error(errorText[result.error]||"No se pudo actualizar la marca roja.");
     await refreshNews();
    }catch(error){$("news-error").textContent=error.message;$("news-error").hidden=false;red.disabled=false;}
   });
   const post=node("button","publish-action","P-X");post.type="button";post.disabled=!!item.published_at;
   post.title="Abrir X con la noticia preparada; confirma la publicación allí";
   post.addEventListener("click",()=>{
    const link=publicationUrl(item);
    const caption=item.title.slice(0,280-link.length-1)+" "+link;
    const prepared=item.origin==="trend_hourly"?(item.x_text+"\n"+link):research?research.x_text:caption;
    window.open("https://twitter.com/intent/tweet?text="+encodeURIComponent(prepared),"_blank","noopener,noreferrer");
   });
   const published=node("button","publish-action",item.published_at?"PU ✓":"PU");
   published.type="button";published.disabled=!!item.published_at;
   published.title="Registrar una publicación ya realizada en X";
   published.addEventListener("click",()=>void action(item,"published"));
   controls.append(red,remove);
   if(data.radar_inv_enabled===true&&item.origin!=="trend_hourly"&&!item.published_at){
    const busy=["QUEUED","RUNNING"].includes(inv?.state);
    const button=node("button","publish-action",busy?(inv.state==="RUNNING"?"INV · en curso":"INV · pendiente"):"INV");
    button.type="button";button.disabled=busy;
    button.title="Investigar esta noticia Radar en ChatGPT y actualizar la misma ficha";
    button.addEventListener("click",async()=>{
     button.disabled=true;
     try{
      const response=await fetch("/api/radar-inv",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","x-ttv2-action":"1"},body:JSON.stringify({event_id:item.id,base_verified_at:item.verified_at})});
      const result=await response.json();
      if(!response.ok){
       const errors={radar_inv_stale:"El Radar ha actualizado esta noticia. Actualiza la lista y pulsa INV de nuevo.",radar_inv_busy_or_blocked:"Ya hay un INV pendiente o la noticia está bloqueada.",radar_inv_source_unavailable:"No se puede comprobar la noticia actual del Radar. Inténtalo más tarde.",radar_inv_storage_unavailable:"No se ha podido guardar INV en el servidor.",radar_inv_disabled:"INV está desactivado.",invalid_identity:"La identificación de la noticia no es válida.",invalid_payload:"La solicitud INV no es válida.",method_not_allowed:"Solicitud INV rechazada por seguridad.",unauthorized:"Sesión caducada. Accede de nuevo."};
       throw Error((errors[result.error]||"No se pudo guardar INV.")+" ["+response.status+"]");
      }
      if(result.state!=="QUEUED"||result.event_id!==item.id||result.base_verified_at!==item.verified_at||typeof result.request_id!=="string")throw Error("No se pudo confirmar el recibo exacto de INV. Actualiza la lista antes de reintentar.");
      await refreshNews();
     }catch(error){$("news-error").textContent=error.message;$("news-error").hidden=false;button.disabled=false;}
    });
    controls.append(button);
    if(["FAILED","EXPIRED","STALE"].includes(inv?.state))controls.append(node("span","news-meta","INV · revisar / reintentar"));
   }
   controls.append(post);
   if(data.bol_controls_enabled===true&&item.origin==="trend_hourly"&&!item.published_at){
    if(item.bol_order&&item.bol_order.state!=="incident"){
     controls.append(node("span","news-meta","BOL · "+(item.bol_order.state==="running"?"en curso":"pendiente")));
    }else{
     for(const [choice,label] of [["rewrite","REHACER"],["defer","APLAZAR"]]){
      const control=node("button","publish-action",label);control.type="button";
      control.addEventListener("click",async()=>{control.disabled=true;try{await action(item,choice);}finally{control.disabled=false;}});
      controls.append(control);
     }
    }
   }
   // BOL uses the approved related trend image. No publication or PU action.
   if(item.origin==="trend_hourly"&&item.image_url){
    const pia=node("button","publish-action","P-IA");pia.type="button";
    pia.disabled=!!item.published_at;
    pia.title="Compartir imagen IA y texto preparado para X";
    pia.addEventListener("click",async()=>{
     pia.disabled=true;
     try{
      const response=await fetch(bolImageUrl(item),{credentials:"same-origin",cache:"no-store"});
      if(!response.ok)throw Error("No se ha podido obtener la imagen.");
      const blob=await response.blob();
      const ext={"image/png":"png","image/jpeg":"jpg","image/webp":"webp"}[blob.type];
      if(!ext)throw Error("La imagen no tiene un formato compatible.");
      const file=new File([blob],item.id+"."+ext,{type:blob.type});
      const text=item.x_text+"\n"+publicationUrl(item);
      if(navigator.canShare?.({files:[file]})&&navigator.share){
       await navigator.share({files:[file],text});
      }else{
       const url=URL.createObjectURL(blob),link=node("a");
       link.href=url;link.download=file.name;document.body.append(link);link.click();link.remove();
       setTimeout(()=>URL.revokeObjectURL(url),60000);
       let message="Imagen descargada. Adjunta el archivo al publicar en X.";
       try{await navigator.clipboard.writeText(text);message="Imagen descargada y texto copiado. Adjunta la imagen al publicar en X.";}catch{}
       $("news-error").textContent=message;$("news-error").hidden=false;
      }
     }catch(error){
      if(error?.name!=="AbortError"){
       $("news-error").textContent=error?.name==="TypeError"?"No se pudo cargar la imagen desde TTActualidad. Comprueba la conexión y vuelve a intentarlo.":error?.message||"No se ha podido compartir la imagen IA.";
       $("news-error").hidden=false;
      }
     }finally{pia.disabled=!!item.published_at;}
    });
    controls.append(pia);
   }
   controls.append(published);card.append(controls);list.append(card);
   if(item.origin==="trend_hourly"){
    const extra=node("div","news-derived-tools");
    const copy=node("button","publish-action","Copiar texto X");copy.type="button";
    copy.addEventListener("click",async()=>{try{await navigator.clipboard.writeText(item.x_text+"\n"+publicationUrl(item));copy.textContent="Copiado ✓";}catch{copy.textContent="No se pudo copiar";}});
    extra.append(copy);
    card.append(extra);
   }
  }
  $("news-page").textContent="Página "+data.page+" de "+data.pages;
  $("news-prev").disabled=data.page<=1;$("news-next").disabled=data.page>=data.pages;
  $("news-pagination").hidden=data.pages<=1;state.page=data.page;
 }
 async function refreshNews(){
  if(state.controller)state.controller.abort();
  const controller=new AbortController();state.controller=controller;state.loading=true;
  const button=$("refresh");button.disabled=true;button.classList.add("loading-refresh");
  $("news-list").setAttribute("aria-busy","true");
  const timeout=setTimeout(()=>controller.abort(),20000);
  try{
   const focus=state.focus;state.focus=null;
   const qs=new URLSearchParams({q:state.query,page:String(state.page),related:"1"});
   if(focus){qs.set("focus_id",focus.id);qs.set("focus_at",focus.at);}
   if(state.withoutR)qs.set("without_r","1");
   const response=await fetch("/api/news-master?"+qs,{credentials:"same-origin",cache:"no-store",signal:controller.signal});
   if(!response.ok)throw Error("No se pudo cargar la lista de noticias. Inténtalo de nuevo.");
   const data=await response.json();
   if(data.project!=="ttittulares-v2"||data.kind!=="master_news"||!Array.isArray(data.items))throw Error("La lista de noticias no está disponible.");
   if(state.controller!==controller)return;
   render(data);$("news-error").hidden=true;
   if(focus){
    const target=Array.from($("news-list").children).find(c=>c.dataset.newsId===focus.id&&c.dataset.newsVerifiedAt===focus.at);
    if(data.related_focus_found===true&&target)target.scrollIntoView({block:"start"});
    else{$("news-error").textContent="La ficha relacionada ha cambiado o ya no está disponible."; $("news-error").hidden=false;}
   }
  }catch(error){
   if(state.controller!==controller)return;
   $("news-error").textContent=error.name==="AbortError"?"La consulta ha tardado demasiado. Inténtalo de nuevo.":error.message;
   $("news-error").hidden=false;
   $("radar-time").textContent="Radar · actualización no disponible";
   $("news-list").replaceChildren(node("p","news-empty","No se ha podido cargar la lista de noticias."));
  }finally{
   clearTimeout(timeout);
   if(state.controller===controller){state.controller=null;state.loading=false;button.disabled=false;button.classList.remove("loading-refresh");$("news-list").setAttribute("aria-busy","false");}
  }
 }
 const redFilter=$("red-filter");
 if(redFilter)redFilter.addEventListener("click",()=>{
  state.withoutR=!state.withoutR;state.page=1;
  redFilter.setAttribute("aria-pressed",String(state.withoutR));
  redFilter.textContent=state.withoutR?"Mostrar todo":"Solo sin R";
  redFilter.title=state.withoutR?"Mostrar todas las noticias":"Mostrar únicamente noticias sin marca roja";
  $("news-list").classList.toggle("without-r",state.withoutR);
  void refreshNews();
 });
 let timer;
 $("news-search").addEventListener("input",()=>{clearTimeout(timer);timer=setTimeout(()=>{state.query=$("news-search").value.trim();state.page=1;void refreshNews();},350);});
 $("news-prev").addEventListener("click",()=>{state.page--;void refreshNews();});
 $("news-next").addEventListener("click",()=>{state.page++;void refreshNews();});
 $("refresh").addEventListener("click",()=>void refreshNews());
 void refreshNews();void refreshPublications();
 setInterval(()=>{if(!document.hidden&&!state.loading){void refreshNews();void refreshPublications();}},90000);
})();
