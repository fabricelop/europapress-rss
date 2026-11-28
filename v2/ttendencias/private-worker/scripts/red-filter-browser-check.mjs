import assert from "node:assert/strict";
import fs from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import {chromium} from "playwright";
import {projectMaster} from "../src/news-master.js";

const stamp="2026-11-28T07:00:00Z";
const trendId=i=>"trv2-"+String(i).padStart(24,"0");
const newsId=i=>"ttn2-"+String(i).padStart(24,"0");
const trends=Array.from({length:30},(_,i)=>({trend_id:trendId(i),rank:i+1,name:"Tema "+i,revision:1,entered_top30_at:stamp,captured_at:stamp,movement:"entry",status:"explicada",explanation:"Texto de prueba para comprobar el filtro.",image_suppressed:true,image_available:false,previous_rank:null}));
const master={project:"ttittulares-v2",schema_version:1,kind:"master_news",observed_at:stamp,items:Array.from({length:85},(_,i)=>({id:newsId(i),title:"Noticia "+i,verified_at:new Date(Date.parse(stamp)-i*60000).toISOString(),sources:[{source:"Prueba"}]}))};
const feed={project:"ttactualidad-v2",country:"ES",count:30,captured_at:stamp,items:trends};
let marks={},flags=[],writes=0,unexpected=0;
const reset=()=>{
 marks=Object.fromEntries(trends.filter((_,i)=>i%3===0).map(x=>[x.trend_id,stamp]));
 flags=master.items.filter((_,i)=>i%3===0).map(x=>({event_id:x.id,marked_red:1}));
};
reset();
const dist=path.resolve("dist");
const server=http.createServer(async(req,res)=>{
 const u=new URL(req.url,"http://localhost");
 const json=value=>{res.setHeader("Content-Type","application/json");res.end(JSON.stringify(value));};
 if(req.method==="POST"){
  let raw="";for await(const chunk of req)raw+=chunk;
  const data=JSON.parse(raw);
  if(u.pathname==="/api/marks"){writes++;if(data.marked)marks[data.trend_id]=stamp;else delete marks[data.trend_id];return json({marked_at:stamp});}
  if(u.pathname==="/api/news-master-action"&&data.action==="red"){writes++;flags=flags.filter(x=>x.event_id!==data.id);if(data.value)flags.push({event_id:data.id,marked_red:1});return json({ok:true});}
  unexpected++;res.statusCode=400;return json({ok:false});
 }
 if(u.pathname==="/api/state/web-top30.json")return json(feed);
 if(u.pathname==="/api/marks")return json({marks});
 if(u.pathname==="/api/news-master")return json(projectMaster(master,flags,u.searchParams,{privateView:true}));
 if(u.pathname.includes("publication-count")||u.pathname==="/api/news-master-publications")return json({count:0,events:[]});
 if(u.pathname.startsWith("/api/"))return json({requests:[],images:[]});
 const file=path.join(dist,u.pathname==="/"?"/index.html":u.pathname);
 try{res.setHeader("Content-Type",file.endsWith(".js")?"text/javascript":file.endsWith(".css")?"text/css":"text/html");res.end(await fs.readFile(file));}catch{res.statusCode=404;res.end();}
});
await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
const browser=await chromium.launch({headless:true,args:["--no-sandbox"]});
const origin="http://127.0.0.1:"+server.address().port;
try{
 for(const width of [320,390,1280]){
  reset();const before=writes;
  const page=await browser.newPage({viewport:{width,height:850}});
  const errors=[];page.on("pageerror",e=>errors.push(e.message));
  await page.route("https://ttactualidad.rainyraven22.chatgpt.site/api/manual-v2-image/catalog",route=>route.fulfill({json:{schema_version:1,images:[]}}));
  await page.goto(origin+"/");
  const filter=page.locator("#red-filter");
  const waitTrends=n=>page.waitForFunction(n=>document.querySelectorAll("details.trend:not([hidden])").length===n,n);
  await waitTrends(30);
  assert.equal(await filter.getAttribute("aria-pressed"),"false");
  await filter.click();await waitTrends(20);
  assert.equal(await page.locator("details.trend.marked-red:not([hidden])").count(),0);
  assert.equal(await page.locator("#top30-without-r").textContent(),"20/30");
  assert.equal(writes,before);
  await page.locator("details.trend:not([hidden]) .red-toggle").first().click();await waitTrends(19);
  await filter.click();await waitTrends(30);
  assert.equal(await page.locator("details.trend.marked-red").count(),11);
  await filter.click();await waitTrends(19);
  await page.locator("#refresh").click();await page.waitForFunction(()=>!document.getElementById("refresh").disabled);
  await waitTrends(19);
  assert.equal(await filter.getAttribute("aria-pressed"),"true");
  assert.equal(writes,before+1);
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.goto(origin+"/?view=noticias");
  const waitNews=async(total,count)=>{await page.waitForFunction(({total,count})=>document.querySelector("#news-count").textContent.startsWith(total+" ")&&document.querySelectorAll("#news-list .news-card").length===count,{total,count});};
  await waitNews(85,40);
  assert.equal(await filter.getAttribute("aria-pressed"),"false");
  await filter.click();await waitNews(56,40);
  assert.equal(await page.locator(".news-card.marked-red").count(),0);
  assert.equal(writes,before+1);
  await page.locator("#news-next").click();await waitNews(56,16);
  await page.waitForFunction(()=>document.querySelector("#news-page").textContent==="Página 2 de 2");
  await filter.click();await waitNews(85,40);
  assert.equal(await page.locator("#news-page").textContent(),"Página 1 de 3");
  assert.ok(await page.locator(".news-card.marked-red").count()>0);
  await filter.click();await waitNews(56,40);
  await page.locator(".news-card .news-red-mark").first().click();await waitNews(55,40);
  assert.equal(await page.locator(".news-card.marked-red").count(),0);
  await page.locator("#news-search").fill("Noticia 0");await waitNews(0,0);
  await filter.click();await waitNews(1,1);
  assert.equal(await page.locator(".news-card.marked-red").count(),1);
  assert.equal(writes,before+2);
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert.deepEqual(errors,[]);
  await page.close();
  console.log("TT_V2_RED_FILTER_DESKTOP_MOBILE_OK="+width);
 }
 assert.equal(unexpected,0);
}finally{await browser.close();await new Promise(resolve=>server.close(resolve));}
