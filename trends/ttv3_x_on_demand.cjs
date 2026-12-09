'use strict';
// Standalone V3 pilot. No scheduled tasks, Git writes, Telegram, or paid calls.
// Only enable live browser collection if X has expressly authorized this use.
const { cleanName, searchMixed, validPost } = require('./x_context.js');
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
function validate(input) {
  if (!input || !UUID.test(String(input.request_id || '')) ||
      !/^[A-Za-z0-9_-]{6,80}$/.test(String(input.trend_id || '')) ||
      typeof input.identity !== 'string' || !input.identity.trim() || input.identity.length > 200 ||
      !Number.isSafeInteger(input.revision) || input.revision < 0 ||
      typeof input.name !== 'string' || input.name.length > 90 ||
      !cleanName(input.name) || /[\u0000-\u001f\u007f]/.test(input.name))
    throw new Error('INVALID_REQUEST');
  return { request_id: input.request_id, trend_id: input.trend_id,
    identity: input.identity, revision: input.revision, name: cleanName(input.name) };
}
function receipt(req, state, extra = {}) {
  return { ...req, state, source: 'x_browser_authorized', ...extra };
}
async function run(input, deps = {}) {
  const req = validate(input);
  if (input.evidence_status !== 'INSUFFICIENT')
    return receipt(req, 'SKIPPED', { reason: 'evidence_not_insufficient', posts: [] });
  const env = deps.env || process.env;
  if (env.TTV3_X_WRITTEN_AUTHORIZATION_VERIFIED !== '1')
    return receipt(req, 'BLOCKED', { reason: 'authorization_unverified', posts: [] });
  if (!env.X_AUTH_TOKEN || !env.X_CT0)
    return receipt(req, 'BLOCKED', { reason: 'authentication_missing', posts: [] });
  let browser, context, result;
  try {
    browser = await (deps.launch || (() => require('playwright').chromium.launch({ headless: true, ...(process.platform === 'win32' ? { channel: 'chrome' } : {}) })))();
    context = await browser.newContext({ locale: 'es-ES', timezoneId: 'Europe/Madrid' });
    await context.addCookies([
      { name: 'auth_token', value: env.X_AUTH_TOKEN, domain: '.x.com', path: '/', httpOnly: true, secure: true, sameSite: 'None' },
      { name: 'ct0', value: env.X_CT0, domain: '.x.com', path: '/', secure: true, sameSite: 'Lax' }
    ]);
    const found = await (deps.search || searchMixed)(context, { id: req.trend_id, revision: req.revision, name: req.name });
    if ([403,429].includes(found.http_status))
      result = receipt(req, 'BLOCKED', { reason: 'x_http_restriction', http_status: found.http_status, posts: [] });
    else if (found.status === 'ok' || found.status === 'empty') {
      const now = deps.now ? deps.now() : Date.now();
      const posts = [...new Map((found.posts || []).filter(p => validPost(p,now))
        .filter(p => p.url.endsWith('/status/' + String(p.id)))
        .map(p => [String(p.id), { id: String(p.id), author: String(p.author || ''), datetime: p.datetime,
          url: p.url, text: p.text.slice(0,900), ...(p.search_mode ? {search_mode:p.search_mode} : {}) }])).values()].slice(0,20);
      result = receipt(req, posts.length ? 'COMPLETE' : 'EMPTY', { searched_at: found.searched_at, posts });
    } else result = receipt(req,'FAILED',{reason: String(found.reason || 'search_failed').slice(0,80), posts: []});
  } catch (_) {
    result = receipt(req, 'FAILED', { reason: 'browser_failure', posts: [] });
  } finally {
    if (context) { try { await context.close(); } catch (_) {} }
    if (browser) { try { await browser.close(); } catch (_) { result = receipt(req,'FAILED',{reason:'browser_cleanup_failed',posts:[]}); } }
  }
  return result;
}
async function main() {
  let chunks = '', size = 0;
  for await (const chunk of process.stdin) {
    size += chunk.length; if (size > 8192) throw new Error('INPUT_TOO_LARGE');
    chunks += chunk.toString('utf8');
  }
  const result = await run(JSON.parse(chunks));
  process.stdout.write(JSON.stringify(result) + '\n');
  if (!['COMPLETE','EMPTY'].includes(result.state)) process.exitCode = 2;
}
if (require.main === module) main().catch(() => { console.error('TTV3_X_INVALID_OR_FAILED'); process.exitCode = 1; });
module.exports = { validate, run };
