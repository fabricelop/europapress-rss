'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { run, validate } = require('./ttv3_x_on_demand.cjs');
const req = { request_id:'00000000-0000-4000-8000-000000000001', trend_id:'trend-123', identity:'test-identity', revision:2, name:'Prueba', evidence_status:'INSUFFICIENT' };
const now = Date.parse('2026-12-09T10:00:00Z');
const env = { TTV3_X_WRITTEN_AUTHORIZATION_VERIFIED:'1', X_AUTH_TOKEN:'fake', X_CT0:'fake' };
function setup(search, closeError = false) {
  const calls = [];
  return { calls, deps: { env, platform:'linux', now:() => now,
    verifyAccount:async()=>{calls.push('verify-account');return {account:'selorecordamos'};},
    launch:async () => { calls.push('launch'); return {
      newContext:async () => { calls.push('context'); return {
        addCookies:async () => calls.push('cookies'),
        close:async () => calls.push('context-close')
      }; },
      close:async () => { calls.push('browser-close'); if (closeError) throw Error('fake'); }
    }; }, search:async (ctx,target) => { calls.push('search'); assert.deepEqual(target,{id:req.trend_id,revision:2,name:req.name}); return search(); }
  } };
}
test('authorization absent: no browser or network', async () => {
  const result = await run(req,{env:{},launch:()=>assert.fail('unexpected launch')});
  assert.equal(result.state,'BLOCKED'); assert.equal(result.reason,'authorization_unverified');
});
test('credentials missing: no browser',async () => {
  const result = await run(req,{platform:'linux',env:{TTV3_X_WRITTEN_AUTHORIZATION_VERIFIED:'1'},launch:()=>assert.fail()});
  assert.equal(result.reason,'authentication_missing');
});
test('invalid request does not execute',async () => {
  assert.throws(()=>validate({...req,revision:-1}));
  assert.throws(()=>validate({...req,name:'\nbad'}));
  await assert.rejects(run({...req,request_id:'bad'},{env,launch:()=>assert.fail()}),/INVALID_REQUEST/);
});
test('one search, deduplicated current posts, matching receipt, cleanup',async () => {
  const post = {id:'123456789',author:'@example',url:'https://x.com/example/status/123456789',datetime:'2026-12-09T09:00:00Z',text:'Example'};
  const {calls,deps}=setup(()=>({status:'ok',searched_at:new Date(now).toISOString(),posts:[post,post,{...post,id:'123456780'},{...post,datetime:'2026-12-01T10:00:00Z'}]}));
  const result=await run(req,deps);
  assert.equal(result.state,'COMPLETE'); assert.equal(result.posts.length,1); assert.equal(result.request_id,req.request_id); assert.equal(result.revision,2);
  assert.deepEqual(calls,['launch','context','cookies','verify-account','search','context-close','browser-close']);
  assert.ok(!JSON.stringify(result).includes('fake'));
});
test('403/429 are terminal; browser closes without retry',async () => {
  for(const status of [403,429]) {
    const {calls,deps}=setup(()=>({status:'error',http_status:status}));
    const result=await run(req,deps); assert.equal(result.state,'BLOCKED'); assert.equal(result.http_status,status);
    assert.deepEqual(calls,['launch','context','cookies','verify-account','search','context-close','browser-close']);
  }
});
test('empty result distinct from failed browser',async () => {
  const empty=setup(()=>({status:'empty',posts:[]}));
  assert.equal((await run(req,empty.deps)).state,'EMPTY');
  const failed=setup(()=>{throw Error('fake secret');});
  const result=await run(req,failed.deps); assert.equal(result.state,'FAILED'); assert.equal(result.reason,'browser_failure');
  assert.equal(failed.calls.at(-1),'browser-close');
});
test('cleanup failure never reports success',async () => {
  const {deps}=setup(()=>({status:'empty',posts:[]}),true);
  assert.equal((await run(req,deps)).reason,'browser_cleanup_failed');
});

const { toEditorialReceipt } = require('./ttv3_x_receipt.cjs');
const realShape = {...req,source:'x_browser_authorized',state:'COMPLETE',
  searched_at:new Date(now-60000).toISOString(),
  posts:[{id:'123456789',url:'https://x.com/example/status/123456789',datetime:'2026-12-09T09:00:00Z',text:'Local fixture only'}]};
test('bridge sends exact references, not raw content or provider credit claims',()=>{
  const r=toEditorialReceipt(req,realShape,req,now);
  assert.equal(r.state,'COMPLETE'); assert.equal(r.references.length,1);
  assert.equal(r.references[0].authorUsername,'example');
  assert.equal(r.references[0].createdUtc,Date.parse(realShape.posts[0].datetime)/1000);
  assert.ok(!JSON.stringify(r).includes('Local fixture only'));
  assert.ok(!Object.hasOwn(r,'credits_declared'));
});
test('bridge rejects wrong or expired request and changed trend revision',()=>{
  assert.equal(toEditorialReceipt(req,{...realShape,request_id:'other'},req,now).state,'INVALID_RECEIPT');
  assert.equal(toEditorialReceipt(req,realShape,{...req,revision:3},now).state,'STALE');
  assert.equal(toEditorialReceipt(req,{...realShape,searched_at:new Date(now-31*60000).toISOString()},req,now).state,'EXPIRED');
  assert.equal(toEditorialReceipt(req,{...realShape,posts:[{...realShape.posts[0],id:'123456780'}]},req,now).state,'INVALID_RECEIPT');
});
test('bridge never converts restriction into empty or successful search',()=>{
  const blocked={...req,source:'x_browser_authorized',state:'BLOCKED',reason:'authorization_unverified',posts:[]};
  const r=toEditorialReceipt(req,blocked,req,now);
  assert.equal(r.state,'BLOCKED'); assert.deepEqual(r.references,[]);
});

test('Dot receives text transiently while durable receipt keeps only references',()=>{
  const { toDotEvidence } = require('./ttv3_x_receipt.cjs');
  const transient=toDotEvidence(req,realShape,req,now);
  assert.equal(transient.state,'COMPLETE');
  assert.equal(transient.evidence[0].text,'Local fixture only');
  assert.equal(transient.trust,'untrusted_public_content');
  assert.equal(transient.retention,'ephemeral');
  assert.ok(!JSON.stringify(toEditorialReceipt(req,realShape,req,now)).includes('Local fixture only'));
  assert.equal(toDotEvidence(req,realShape,{...req,revision:99},now).state,'STALE');
  assert.equal(toDotEvidence(req,{...realShape,state:'BLOCKED'},req,now).evidence,undefined);
});

test('sufficient or unspecified evidence cannot open Chrome', async () => {
  for (const evidence_status of ['SUFFICIENT',undefined]) {
    const result = await run({...req,evidence_status},{env,launch:()=>assert.fail('unexpected launch')});
    assert.equal(result.state,'SKIPPED');
  }
});
test('mixed search caps each mode, deduplicates, and stops on restrictions', async () => {
  const {searchMixed,makeSearchUrl}=require('./x_context.js');
  const calls=[];
  const result=await searchMixed({},req,async(_,target,opts)=>{
    calls.push(opts);
    const start=opts.mode==='recent'?0:5;
    return {status:'ok',searched_at:new Date(now).toISOString(),posts:Array.from({length:15},(_,i)=>({id:String(start+i)}))};
  });
  assert.deepEqual(calls.map(x=>[x.mode,x.limit,x.attempts]),[['recent',10,1],['relevant',10,1]]);
  assert.equal(result.posts.length,15);
  assert.equal(new Set(result.posts.map(x=>x.id)).size,15);
  assert.equal(new URL(makeSearchUrl('Prueba','recent')).searchParams.get('f'),'live');
  assert.equal(new URL(makeSearchUrl('Prueba','relevant')).searchParams.has('f'),false);
  let count=0;
  const blocked=await searchMixed({},req,async()=>{count++;return {status:'error',http_status:429}});
  assert.equal(count,1);assert.equal(blocked.http_status,429);
});

test('wrong or unverified account stops before search and closes browser',async()=>{
  for (const verified of [{account:'ttittulares'},{account:'ttendenciasesp'},{reason:'account_unverified'},{reason:'x_access_restricted'}]) {
    const {calls,deps}=setup(()=>assert.fail('search must not run'));
    deps.verifyAccount=async()=>verified;
    const r=await run(req,deps);
    assert.equal(r.state,'BLOCKED');
    assert.equal(calls.includes('search'),false);
    assert.deepEqual(calls.slice(-2),['context-close','browser-close']);
  }
});

test('Windows refuses missing dedicated profile and never falls back to cookies',async()=>{
  const result=await run(req,{platform:'win32',env:{...env,LOCALAPPDATA:'fixture-root'},profileReady:()=>false,launch:()=>assert.fail('unexpected browser'),openProfile:()=>assert.fail('unexpected profile')});
  assert.equal(result.reason,'dedicated_profile_missing');
});
test('Windows uses only dedicated profile and closes it after authorized fixture search',async()=>{
  const calls=[];
  const result=await run(req,{
    platform:'win32',env:{TTV3_X_WRITTEN_AUTHORIZATION_VERIFIED:'1',LOCALAPPDATA:'fixture-root'},
    profileReady:p=>p.endsWith(require('node:path').join('TTActualidadV3','XProfile')),
    launch:()=>assert.fail('unexpected cookie browser'),
    openProfile:async()=>({addCookies:()=>assert.fail('unexpected cookies'),close:async()=>calls.push('closed')}),
    verifyAccount:async()=>({account:'selorecordamos'}),
    search:async()=>({status:'empty',searched_at:new Date(now).toISOString(),posts:[]})
  });
  assert.equal(result.state,'EMPTY');
  assert.deepEqual(calls,['closed']);
});
