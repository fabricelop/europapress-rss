import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {fileURLToPath} from "node:url";
import {dirname,join} from "node:path";

const base=join(dirname(fileURLToPath(import.meta.url)),"..");
const app=readFileSync(join(base,"web-source/app.js"),"utf8");
const built=readFileSync(join(base,"dist/app.js"),"utf8");
const html=readFileSync(join(base,"dist/index.html"),"utf8");
const css=readFileSync(join(base,"dist/styles.css"),"utf8");
const start=app.indexOf("function markedDuringCurrentStay(item,marks)");
const end=app.indexOf("\nfunction updateTop30WithoutRCounter()",start);
assert.ok(start>0&&end>start,"counter helper exists");
const count=new Function(app.slice(start,end)+"\nreturn countTop30WithoutR;")();
const entry="2026-11-24T10:00:00Z",mark="2026-11-24T10:05:00Z",later="2026-11-24T10:15:00Z";
const top=Array.from({length:30},(_,i)=>({rank:i+1,trend_id:"trv2-"+String(i+1).padStart(24,"0"),entered_top30_at:entry}));

test("unmarked count and card R ignore marks from previous stays",()=>{
 assert.equal(count(top,{}),30);
 const marks=Object.fromEntries(top.slice(0,12).map(x=>[x.trend_id,mark]));
 marks["trv2-old-id-not-in-top30"]=mark;
 assert.equal(count(top,marks),18);
 assert.equal(count(top,{...marks,[top[12].trend_id]:mark}),17);
 assert.equal(count(top,{...marks,[top[0].trend_id]:undefined}),19);
 const returning=top.map((x,i)=>i===0?{...x,entered_top30_at:later}:x);
 assert.equal(count(returning,marks),19,"reentry immediately unmarked even before DB cleanup");
 assert.equal(count(returning,{...marks,[top[0].trend_id]:"2026-11-24T10:16:00Z"}),18);
 const moved=top.map((x,i)=>i===0?{...x,rank:2}:i===1?{...x,rank:1}:x);
 assert.equal(count(moved,marks),18,"position change does not reset R");
 const without={...marks};delete without[top[0].trend_id];
 assert.equal(count(top,without),19);
 assert.equal(count([...top,{rank:31,trend_id:"outside"}],marks),18);
 assert.equal(count(top.slice(0,29),marks),null,"incomplete ranking cannot claim 30");
});

test("two distinct counters sit to the right of both tabs in a sticky double header",()=>{
 assert.match(html, /class="sticky-shell"><header id="top-bar"/);
 assert.match(html, /id="nav-news"[^>]*>Noticias<\/a><div class="nav-counters"><span id="top30-without-r"/);
 assert.match(html, /id="top30-without-r"[^>]*aria-live="polite" hidden/);
 assert.match(html, /id="news-after-red"[^>]*aria-live="polite" hidden/);
 assert.match(css, /\.sticky-shell\{position:sticky;top:env\(safe-area-inset-top\)/);
 assert.match(css, /\.section-nav \.nav-counters\{margin-left:auto/);
 assert.match(css, /\.section-nav \.news-after-red\{/);
 assert.match(built, /function countTop30WithoutR\(items,marks\)/);
 assert.match(app, /button\.title=next\?"Quitar marca roja":"Marcar en rojo";\s*updateTop30WithoutRCounter\(\)/);
 assert.match(app, /root\.append\(card\);\s*}\s*updateTopicIcons\(\);\s*updateTop30WithoutRCounter\(\)/);
 assert.match(app, /if\(!node\)return/);
 assert.match(app, /if\(!newsViewMode\)try\{await loadNewsAfterRedCounter\(\)\}catch\{\}/);
});

test("Noticias independently fetches Top 30 and R marks despite skipping the trend renderer",async()=>{
 const start=app.indexOf("async function refreshTrendsBadgeOnly()");
 const end=app.indexOf("\nasync function refresh()",start);
 assert.ok(start>0&&end>start,"Noticias must have its own refresh for the shared Tendencias badge");
 const state={items:[]};let gotMarks=false,updated=false;
 const fetch=async url=>{
  assert.match(url,/^\/api\/state\/web-top30\.json\?v=/);
  return {ok:true,json:async()=>({items:top.slice().reverse()})};
 };
 const refresh=new Function("BASE","fetch","valid","loadSharedMarks","state","updateTop30WithoutRCounter",
  app.slice(start,end)+"\nreturn refreshTrendsBadgeOnly;")(
   "/api/state/",fetch,x=>x,async()=>{gotMarks=true},state,()=>{updated=true});
 await refresh();
 assert.equal(state.items.length,30);
 assert.equal(state.items[0].rank,1);
 assert.ok(gotMarks&&updated,"both real server marks and the badge must be refreshed");
 assert.match(app,/if\(newsViewMode\)\{\s*updateTop30WithoutRCounter\(\);\s*void refreshTrendsBadgeOnly\(\)/);
 assert.match(app,/if\(newsViewMode\)void refreshTrendsBadgeOnly\(\)/);
 assert.match(app,/if\(remaining===null\)\{node\.textContent="—\/30";/);
});

test("News badge coalesces repeated trend refreshes but respects the manual refresh and five-minute interval",async()=>{
 const start=app.indexOf("let newsCounterCheckedAt=0,newsCounterPending=null;");
 const end=app.indexOf('addEventListener("ttv2:news-master-refreshed"',start);
 assert.ok(start>=0&&end>start);
 let now=1000000,requests=0,display=0;
 const read=new Function("fetch","Date","updateNewsAfterRedCounter",
  app.slice(start,end)+"\nreturn {load:loadNewsAfterRedCounter,force:()=>{newsCounterCheckedAt=0;}};")(
   async()=>{requests++;return {ok:true,json:async()=>({project:"ttittulares-v2",kind:"master_news",unmarked_since_last_red:requests})}},
   {now:()=>now},value=>{display=value});
 await Promise.all([read.load(),read.load(),read.load()]);
 assert.equal(requests,1);assert.equal(display,1);
 now+=299000;await read.load();assert.equal(requests,1);
 now+=1001;await read.load();assert.equal(requests,2);
 read.force();await read.load();assert.equal(requests,3);
});
