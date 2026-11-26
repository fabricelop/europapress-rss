"use strict";
// Manual bulletin only. Never starts editorial work merely by loading V2.
(()=>{
 const make=(tag,cls,text)=>{const el=document.createElement(tag);if(cls)el.className=cls;if(text!==undefined)el.textContent=text;return el;};
 const header=document.getElementById("top-bar");
 if(!header)return;
 const open=make("button","bol-header-button","BOL");open.id="bol-open";open.type="button";
 open.title="Elegir tendencias para un boletín de Noticias";
 open.setAttribute("aria-label","BOL: preparar boletín manual de noticias");
 header.insertBefore(open,document.getElementById("publication-summary"));

 const dialog=make("dialog","bol-dialog");dialog.id="bol-dialog";
 dialog.setAttribute("aria-labelledby","bol-title");
 const heading=make("div","bol-heading");
 heading.append(make("h2","","Boletín manual · BOL"));heading.firstChild.id="bol-title";
 const close=make("button","bol-close","Cerrar");close.type="button";
 close.addEventListener("click",()=>dialog.close());heading.append(close);dialog.append(heading);
 dialog.append(make("p","bol-help","Selecciona las tendencias del Top 30 sobre las que quieras preparar noticias. Se agruparán por hechos; no se producirán 30 noticias ni se repetirán las ya publicadas. No se publicará nada en X."));
 const status=make("p","bol-status","Consultando el Top 30…");status.setAttribute("role","status");dialog.append(status);
 const choices=make("div","bol-choices");choices.setAttribute("role","group");choices.setAttribute("aria-label","Tendencias elegidas para el boletín");dialog.append(choices);
 const tools=make("div","bol-tools");
 const all=make("button","bol-secondary","Seleccionar todas");all.type="button";
 const none=make("button","bol-secondary","Quitar selección");none.type="button";
 tools.append(all,none);dialog.append(tools);
 const footer=make("div","bol-footer");
 const count=make("span","bol-counter","0 seleccionadas");
 const submit=make("button","bol-submit","Generar boletín");submit.type="button";submit.disabled=true;
 const inlineError=make("p","bol-inline-error");inlineError.setAttribute("role","alert");inlineError.hidden=true;
 footer.append(count,submit,inlineError);dialog.append(footer);document.body.append(dialog);
 const receipt=make("div","bol-receipt");receipt.id="bol-receipt";
 receipt.setAttribute("role","status");receipt.setAttribute("aria-live","polite");receipt.hidden=true;document.body.append(receipt);
 let receiptTimer;
 const notify=(message,error=false)=>{
  clearTimeout(receiptTimer);receipt.textContent=message;
  receipt.classList.toggle("is-error",error);receipt.hidden=false;
  receiptTimer=setTimeout(()=>{receipt.hidden=true;},12000);
 };
 const setButtonState=state=>{
  open.textContent="BOL";open.classList.toggle("is-pending",state==="QUEUED"||state==="RUNNING");
  open.title=state==="QUEUED"?"BOL solicitado · esperando al PC":state==="RUNNING"?"BOL · noticias en elaboración":"Elegir tendencias para un boletín de Noticias";
 };
 let rows=[],snapshot=null,snapshotSignature="",busy=false,blocked=false;
 const selected=()=>[...choices.querySelectorAll("input[type=checkbox]:checked")].map(input=>({trend_id:input.dataset.id,revision:Number(input.dataset.revision)}));
 const update=()=>{
  const n=selected().length;count.textContent=n+" seleccionada"+(n===1?"":"s");
  submit.disabled=busy||blocked||n===0;
  all.disabled=busy||blocked;none.disabled=busy||blocked;
 };
 function renderRows(){
  choices.replaceChildren();
  for(const item of rows){
   const row=make("label","bol-option");
   const input=make("input");input.type="checkbox";input.dataset.id=item.trend_id;
   input.dataset.revision=String(item.revision);input.addEventListener("change",update);
   const details=make("span","bol-option-text");
   details.append(make("strong","",`#${item.rank} · ${item.name}`));
   details.append(make("small","",item.status==="explicada"?"Explicada":"Sin explicación actual; se investigará desde cero"));
   row.append(input,details);choices.append(row);
  }
  update();
 }
 const messageError={bulletin_already_requested:"Ya hay una solicitud BOL reciente o en curso.",selection_outdated:"La selección ya no coincide con la copia verificada. Cierra y vuelve a abrir BOL.",snapshot_expired:"Esta selección lleva demasiado tiempo abierta. Cierra y vuelve a abrir BOL para renovarla.",snapshot_invalid:"No se ha podido verificar la selección. Cierra y vuelve a abrir BOL.",top30_unavailable:"No se ha podido comprobar el Top 30 en GitHub.",bulletin_control_unavailable:"No se ha podido guardar la solicitud. No se ha lanzado ningún boletín."};
 async function show(){
  if(dialog.open)return;
  rows=[];snapshot=null;snapshotSignature="";blocked=true;receipt.hidden=true;inlineError.hidden=true;status.textContent="Consultando las tendencias…";choices.replaceChildren();update();dialog.showModal();
  try{
   // The same one authenticated request returns the signed, frozen Top30
   // and current BOL status: no second Cloudflare GET and no moving target.
   const current=await fetch("/api/trend-bulletin",{credentials:"same-origin",cache:"no-store"});
   if(!current.ok)throw Error("No se puede consultar BOL o el Top 30.");
   const state=await current.json();
   snapshot=state.snapshot;snapshotSignature=state.snapshot_signature;
   if(!Array.isArray(snapshot?.items)||snapshot.items.length>30||
      !/^[a-f0-9]{64}$/.test(snapshotSignature||""))throw Error("El Top 30 verificado no está disponible.");
   rows=snapshot.items.filter(x=>/^trv2-[a-f0-9]{24}$/.test(x.trend_id)&&Number.isSafeInteger(x.revision)&&x.revision>0)
    .sort((a,b)=>a.rank-b.rank);
   blocked=state.state==="QUEUED"||state.state==="RUNNING";
   setButtonState(state.state);
   status.textContent=blocked?"Ya hay un boletín "+(state.state==="RUNNING"?"en elaboración":"solicitado")+". Espera a que termine antes de crear otro.":
    (state.finished_at?"Último resultado: "+(state.result==="PERSISTED"?`${state.created} noticias creadas`:state.result==="NO_NEWS"?"sin novedades":state.result==="INCIDENT"?"incidencia; consulta registros Windows":state.result||"completado")+". ":"")+"Elige de 1 a 30 tendencias.";
   if(!blocked&&state.report){
    const report=state.report;
    let detail="Último BOL: "+report.created+" nuevas, "+report.updated+" actualizadas.";
    if(report.general_incident)detail+=" Incidencia general ("+report.general_incident+"); no se atribuye a una tendencia concreta.";
    for(const incident of report.incidents||[]){
     detail+=" "+incident.code+": "+(incident.trend_names?.length?incident.trend_names.join(", "):"sin atribución")+".";
    }
    status.textContent=detail+" Elige de 1 a 30 tendencias.";
   }
   renderRows();
  }catch(error){blocked=true;status.textContent=error.message;inlineError.textContent=error.message;inlineError.hidden=false;update();}
 }
 open.addEventListener("click",()=>void show());
 all.addEventListener("click",()=>{choices.querySelectorAll("input").forEach(x=>x.checked=true);update();});
 none.addEventListener("click",()=>{choices.querySelectorAll("input").forEach(x=>x.checked=false);update();});
 submit.addEventListener("click",async()=>{
  if(busy||blocked)return;
  const picked=selected();if(!picked.length)return;
  // The explicit Generar boletín click is the owner's confirmation. Do not
  // add a native confirm() that can appear behind mobile browser chrome.
  busy=true;inlineError.hidden=true;status.textContent="Validando las tendencias seleccionadas…";
  submit.textContent="Enviando orden…";update();
  try{
   // A selected trend is a deliberate editorial choice. A subsequent rank,
   // disappearance or revision change cannot silently replace or remove it.
   if(!snapshot||!snapshotSignature)throw Error("No hay una selección verificada. Abre BOL de nuevo.");
   status.textContent="Guardando la orden BOL…";
   const response=await fetch("/api/trend-bulletin",{method:"POST",credentials:"same-origin",
    headers:{"content-type":"application/json","x-ttv2-action":"1"},
    body:JSON.stringify({selected:picked,snapshot,snapshot_signature:snapshotSignature})});
   let data;try{data=await response.json();}catch{throw Error("La sesión o el servidor no han devuelto un recibo BOL. Comprueba el estado antes de repetir.");}
   if(response.status===409&&data.error==="bulletin_already_requested"&&["QUEUED","RUNNING"].includes(data.state)){
    blocked=true;setButtonState(data.state);dialog.close();
    notify(`Ya existe un boletín ${data.state==="QUEUED"?"en cola":"en elaboración"} con ${data.selected_count} tendencias. No se ha enviado otro. Consulta Noticias al terminar.`);
    return;
   }
   if(!response.ok)throw Error(messageError[data.error]||"La orden no se pudo guardar. No se ha iniciado ningún boletín.");
   if(data.ok!==true||data.selected_count!==picked.length)throw Error("No se pudo verificar el recibo BOL. Consulta el estado antes de repetir la orden.");
   blocked=true;setButtonState(data.state);dialog.close();
   notify(`✓ BOL recibido: ${picked.length} tendencias. El PC elaborará las novedades; aparecerán en Noticias al terminar, con foto visible cuando esté disponible. No se publica en X.`);
  }catch(error){
   status.textContent=error.message;
   inlineError.textContent=error.message;inlineError.hidden=false;
   // Errors remain visible beside the launch button, even after scrolling
   // down through a 30-trend list on an iPhone.
   notify(error.message,true);
  }finally{busy=false;submit.textContent="Generar boletín";update();}
 });
})();
