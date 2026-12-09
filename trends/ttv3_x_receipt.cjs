'use strict';
// Transport-independent bridge contract. Does not reserve or write to production.
// The caller must provide an authenticated, authorized transport and enforce a lease.
const { validate } = require('./ttv3_x_on_demand.cjs');
const SOURCE = 'x_browser_authorized';
function exact(req, receipt) {
  return ['request_id','trend_id','identity','revision','name'].every(k => receipt[k] === req[k]);
}
function toEditorialReceipt(input, receipt, current, now = Date.now()) {
  const req = validate(input);
  if (!current || !['trend_id','identity','revision','name'].every(k=>current[k]===req[k]))
    return { state:'STALE', request_id:req.request_id };
  if (!receipt || !exact(req,receipt) || receipt.source !== SOURCE)
    return { state:'INVALID_RECEIPT', request_id:req.request_id };
  const base = { ...req, provider:SOURCE };
  if (['BLOCKED','FAILED'].includes(receipt.state))
    return { ...base,state:receipt.state,reason:String(receipt.reason||'unknown').slice(0,80),references:[] };
  if (!['COMPLETE','EMPTY'].includes(receipt.state) || !Array.isArray(receipt.posts) || receipt.posts.length>8)
    return { ...base,state:'INVALID_RECEIPT' };
  const fetched=Date.parse(receipt.searched_at);
  if (!Number.isFinite(fetched) || fetched>now || fetched<now-30*60000)
    return { ...base,state:'EXPIRED' };
  const refs = new Map();
  for (const p of receipt.posts) {
    const m=/^https:\/\/x\.com\/([A-Za-z0-9_]{1,15})\/status\/([0-9]{5,25})$/.exec(p?.url||'');
    const t=Date.parse(p?.datetime);
    if (!m || m[2]!==String(p.id) || !Number.isFinite(t) || t>fetched || t<now-48*3600000 ||
        typeof p.text!=='string' || !p.text.trim() || p.text.length>900) continue;
    refs.set(m[2],{id:m[2],authorUsername:m[1],createdUtc:t/1000,url:p.url});
  }
  if (receipt.state==='COMPLETE' && refs.size===0 || receipt.state==='EMPTY' && receipt.posts.length!==0)
    return { ...base,state:'INVALID_RECEIPT' };
  // Only reference metadata goes to durable transport; no raw post body, no fake credits.
  // Dot must assess relevance from authorized evidence and write its own research notes.
  return { ...base,state:refs.size?'COMPLETE':'EMPTY',searched_at:receipt.searched_at,
    references:[...refs.values()] };
}
module.exports={toEditorialReceipt};
