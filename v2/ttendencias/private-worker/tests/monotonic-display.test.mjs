import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";
const app=readFileSync(new URL("../web-source/app.js",import.meta.url),"utf8");
const start=app.indexOf("function stabilizeTrendRows(");
const end=app.indexOf("async function refresh(){",start);
assert.ok(start>=0&&end>start);
const fn=vm.runInNewContext(app.slice(start,end)+"\nstabilizeTrendRows");
const id="trv2-68c0287264824dbae1634fe5";
const entry="2026-11-28T02:03:02Z",stamp="2026-11-28T08:21:04Z";
const saved={trend_id:id,revision:6,entered_top30_at:entry,status:"explicada",captured_at:stamp,explanation:"Explicación ampliada",image_available:true,image_retry:{state:"saved"}};
const old={...saved,status:"en_elaboracion",explanation:"",captured_at:"",image_available:false,image_in_progress:true,image_retry:{state:"generating"}};
test("same episode stale response cannot hide completed text or image",()=>{
 const [v]=fn([saved],[{...old,rank:9}]);
 assert.equal(v.status,"explicada");assert.equal(v.explanation,saved.explanation);
 assert.equal(v.captured_at,stamp);assert.equal(v.image_available,true);assert.equal(v.image_in_progress,false);assert.equal(v.rank,9);
});
test("new revisions, entries and explicit requests win",()=>{
 for(const row of [{...old,revision:7},{...old,entered_top30_at:"2026-11-28T08:30:00Z"},{...old,re_in_progress:true},{...old,status:"incidencia"}])assert.equal(fn([saved],[row])[0],row);
 for(const key of ["re","incident","incidentRetry"])assert.equal(fn([saved],[old],{[key]:[{trend_id:id,base_revision:6}]})[0],old);
});
test("honor suppression, incident and requested same-revision image retry",()=>{
 const generating={...saved,image_available:false,image_in_progress:true,image_retry:{state:"generating"}};
 for(const row of [{...generating,image_suppressed:true},{...generating,image_incident_available:true},{...generating,image_in_progress:false,image_retry:{state:"exhausted"}}])assert.equal(fn([saved],[row])[0],row);
 assert.equal(fn([saved],[generating],{imageRetry:[{trend_id:id,revision:6}]})[0],generating);
 assert.equal(fn([saved],[{...generating,public_image_visible:false}])[0].public_image_visible,false);
});
test("fresh explanations and new images remain authoritative",()=>{
 const newer={...saved,explanation:"new text",captured_at:"2026-11-28T08:35:00Z",image_available:false,image_retry:{state:"pending"}};
 assert.equal(fn([saved],[newer])[0],newer);
 assert.equal(fn([old],[saved])[0],saved);
});
test("no carry-over across missing ranks or failed request control fetches",()=>{
 assert.equal(fn([], [old])[0],old);
 assert.match(app,/state\.items=controlsVerified\?stabilizeTrendRows/);
});
