import test from 'node:test';
import assert from 'node:assert/strict';
import {validateMaster,validateHourly,mergeHourly,fetchCombined,projectMaster} from '../src/news-master.js';

const when='2026-11-22T14:00:00Z';
const id='ttn2-'+'b'.repeat(24);
const radarId='ttn2-'+'a'.repeat(24);
const row=()=>({id,origin:'trend_hourly',story_key:'real-madrid-celta-resultado-final-22nov',
 title:'El Real Madrid confirma una victoria sobre el Celta',
 summary:'El equipo madrileño suma un triunfo en un encuentro contrastado por fuentes distintas.',
 body:'Un hecho deportivo confirmado, con su contexto y fecha. '.repeat(15),
 x_text:'Resultado final verificado tras el partido de fútbol. Consulta la crónica en TTActualidad.',
 new_fact:'El encuentro terminó y el resultado se ha confirmado con fuentes independientes.',
 trend_ids:['trv2-'+'d'.repeat(24)],source_evidence:[
  {url:'https://as.com/futbol/primera/cronica',publisher:'AS',title:'Crónica confirmada'},
  {url:'https://marca.com/futbol/2026/11/22/cronica.html',publisher:'Marca',title:'Datos oficiales confirmados'}],
 image_url:'https://raw.githubusercontent.com/fabricelop/europapress-rss/feature/ttactualidad-v2-clean/v2/ttendencias/generated-images/trv2-'+ 'd'.repeat(24)+'.image',
 verified_at:when});
const hourly=()=>({project:'ttittulares-v2',schema_version:1,kind:'trend_hourly_news',items:[row()]});
const radar=()=>({project:'ttittulares-v2',schema_version:1,kind:'master_news',observed_at:when,
 items:[{id:radarId,title:'Una noticia de radar sin texto de ChatGPT',url:'https://elpais.com/a',verified_at:when,
 sources:Array.from({length:4},(_,i)=>({family:'f'+i,url:'https://fuente'+i+'.example/a'}))}]});

test('a researched hourly story augments, but never replaces, radar',()=>{
 const derived=validateHourly(hourly());
 const merged=mergeHourly(validateMaster(radar()),derived);
 assert.equal(merged.items.length,2);
 assert.equal(merged.items.find(x=>x.id===id).origin,'trend_hourly');
 assert.equal(merged.items.find(x=>x.id===radarId).origin,undefined);
 assert.equal(projectMaster(merged,[]).total,2);
 assert.equal(projectMaster(merged,[{event_id:id,suppressed_at:when}]).total,1);
 assert.equal(merged.items.find(x=>x.id===id).image_url,row().image_url);
 assert.equal(merged.items.find(x=>x.id===id).permalink,
   'https://ttactualidad.rainyraven22.chatgpt.site/noticias/'+id);
 assert.notEqual(merged.items.find(x=>x.id===id).permalink,merged.items.find(x=>x.id===id).url);
});

test('malformed hourly photos, evidence and identities never leak into news',()=>{
 for(const changed of [
  {image_url:'https://evil.example/pic.png'},
  {trend_ids:['not-a-trend']},
  {source_evidence:[row().source_evidence[0]]},
  {x_text:'x'},
  {origin:'fake'},
 ]){
  assert.throws(()=>validateHourly({...hourly(),items:[{...row(),...changed}]}));
 }
});

test('if hourly feed fails or has not deployed, radar remains available',async()=>{
 let calls=0;
 const fetcher=async()=>{calls++;if(calls===1)return {ok:true,text:async()=>JSON.stringify(radar())};
  return {ok:false,status:404,text:async()=>''};};
 const result=await fetchCombined(fetcher);
 assert.equal(result.items.length,1);
 assert.equal(result.items[0].id,radarId);
});

test('BOL can appear alongside the same radar title, while duplicate BOL IDs are suppressed',()=>{
 const base=validateMaster(radar());
 const a=validateHourly(hourly())[0];
 assert.equal(mergeHourly(base,[a,a]).items.length,2);
 // The radar report is brief: a long-form BOL article should not disappear.
 const together=mergeHourly(base,[{...a,title:base.items[0].title}]);
 assert.equal(together.items.length,2);
 assert.equal(together.items.filter(x=>x.origin==="trend_hourly").length,1);
});

test('BOL site permalinks are derived only from the validated stable story ID',()=>{
 const master=mergeHourly(validateMaster(radar()),validateHourly(hourly()));
 const bol=master.items.find(x=>x.id===id);
 assert.equal(bol.permalink,'https://ttactualidad.rainyraven22.chatgpt.site/noticias/'+id);
 assert.equal(bol.url,row().source_evidence[0].url);
 assert.equal(master.items.find(x=>x.id===radarId).permalink,undefined);
 assert.throws(()=>validateHourly({...hourly(),items:[{...row(),id:'javascript:alert(1)'}]}),/HOURLY_NEWS_ROW_INVALID/);
});
