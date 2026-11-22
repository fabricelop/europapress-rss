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
 footer.append(count,submit);dialog.append(footer);document.body.append(dialog);
 let rows=[],busy=false,blocked=false;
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
 const messageError={bulletin_already_requested:"Ya hay una solicitud BOL reciente o en curso.",selection_outdated:"El Top 30 ha cambiado. Cierra y vuelve a abrir BOL para actualizar la selección.",top30_unavailable:"No se ha podido comprobar el Top 30 en GitHub.",bulletin_control_unavailable:"No se ha podido guardar la solicitud. No se ha lanzado ningún boletín."};
 async function show(){
  if(dialog.open)return;
  rows=[];blocked=true;status.textContent="Consultando las tendencias…";choices.replaceChildren();update();dialog.showModal();
  try{
   const [current,list]=await Promise.all([
    fetch("/api/trend-bulletin",{credentials:"same-origin",cache:"no-store"}),
    fetch("/api/state/web-top30.json",{credentials:"same-origin",cache:"no-store"})
   ]);
   if(!current.ok||!list.ok)throw Error("No se puede consultar BOL o el Top 30.");
   const state=await current.json(),top=await list.json();
   if(!Array.isArray(top.items)||top.items.length>30)throw Error("El Top 30 no está disponible.");
   rows=top.items.filter(x=>/^trv2-[a-f0-9]{24}$/.test(x.trend_id)&&Number.isSafeInteger(x.revision)&&x.revision>0)
    .sort((a,b)=>a.rank-b.rank);
   blocked=state.state==="QUEUED"||state.state==="RUNNING";
   status.textContent=blocked?"Ya hay un boletín "+(state.state==="RUNNING"?"en elaboración":"solicitado")+". Espera a que termine antes de crear otro.":
    (state.finished_at?"Último resultado: "+(state.result==="PERSISTED"?`${state.created} noticias creadas`:state.result==="NO_NEWS"?"sin novedades":state.result==="INCIDENT"?"incidencia; consulta registros Windows":state.result||"completado")+". ":"")+"Elige de 1 a 30 tendencias.";
   renderRows();
  }catch(error){blocked=true;status.textContent=error.message;update();}
 }
 open.addEventListener("click",()=>void show());
 all.addEventListener("click",()=>{choices.querySelectorAll("input").forEach(x=>x.checked=true);update();});
 none.addEventListener("click",()=>{choices.querySelectorAll("input").forEach(x=>x.checked=false);update();});
 submit.addEventListener("click",async()=>{
  if(busy||blocked)return;
  const picked=selected();if(!picked.length)return;
  if(!confirm(`¿Solicitar ahora un boletín a partir de ${picked.length} tendencias seleccionadas? Se investigarán noticias nuevas y no se publicará nada automáticamente.`))return;
  busy=true;status.textContent="Guardando la orden BOL…";update();
  try{
   const response=await fetch("/api/trend-bulletin",{method:"POST",credentials:"same-origin",
    headers:{"content-type":"application/json","x-ttv2-action":"1"},body:JSON.stringify({selected:picked})});
   const data=await response.json();
   if(!response.ok)throw Error(messageError[data.error]||"La orden no se pudo guardar. No se ha iniciado ningún boletín.");
   blocked=true;status.textContent=`BOL solicitado para ${picked.length} tendencias. El PC lo recogerá cuando esté encendido y la tarea BOL instalada. Consulta el estado al abrir BOL de nuevo.`;
  }catch(error){status.textContent=error.message;}finally{busy=false;update();}
 });
})();
