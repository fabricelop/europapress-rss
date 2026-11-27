const fs = require('fs');
const path = require('path');
const cp = require('child_process');
const { acquireLock, deliverAssistantItem, recordAssistantDeliveryError, loadState, writeJsonAtomic, deleteTelegramMessage, evaluationMessageIds, deleteEvaluationGroup } = require('./assistant_delivery');
const withGitPublishLock = require('./git_publish_lock');

const baseDir = __dirname;
const repoDir = path.join(baseDir, '..');
const runtimeDir = path.join(baseDir, 'runtime');
const candidatesDir = path.join(baseDir, 'candidates');
const outboxFile = path.join(baseDir, 'telegram-outbox.json');
const stateFile = path.join(runtimeDir, 'telegram-state.json');
const requestsFile = path.join(baseDir, 'requests.json');
const discardedFile = path.join(baseDir, 'discarded.json');
const assistantSentFile = path.join(runtimeDir, 'assistant-output-sent.json');
const outputGroupsFile = path.join(runtimeDir, 'assistant-output-groups.json');
const telegramSentFile = path.join(runtimeDir, 'telegram-sent.json');
const assistantDeliveryStateFile = path.join(runtimeDir, 'assistant-delivery-state.json');
const assistantDeliveryLockFile = path.join(runtimeDir, 'assistant-delivery.lock');
const assistantOutputUrl = 'https://raw.githubusercontent.com/fabricelop/europapress-rss/main/selorecordamos/assistant-output.json';
fs.mkdirSync(runtimeDir, { recursive: true });

const token = process.env.SR_TELEGRAM_BOT_TOKEN || '';
const chatId = String(process.env.SR_TELEGRAM_CHAT_ID || '');
if (!token || !chatId) {
  console.error('Faltan SR_TELEGRAM_BOT_TOKEN y/o SR_TELEGRAM_CHAT_ID.');
  process.exit(2);
}
const api = method => `https://api.telegram.org/bot${token}/${method}`;
const sleep = ms => new Promise(r => setTimeout(r, ms));

function readJson(file, fallback) {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')); }
  catch (_) { return fallback; }
}
function writeJson(file, data) {
  fs.writeFileSync(file, JSON.stringify(data, null, 2) + '\n', 'utf8');
}
function recordDiscardedCandidate(id) {
  const candidate = readJson(path.join(candidatesDir, `${id}.json`), null);
  const doc = readJson(discardedFile, { updated_at: null, items: [] });
  doc.items ||= [];
  if (!doc.items.some(x => String(x && x.id || '') === String(id))) {
    doc.items.push({
      id: String(id),
      discarded_at: new Date().toISOString(),
      user: candidate && candidate.user || null,
      text: candidate && candidate.text || null,
      url: candidate && candidate.url || null,
      datetime: candidate && candidate.datetime || null,
      reason: 'telegram_delete'
    });
    doc.items = doc.items.slice(-1000);
  }
  doc.updated_at = new Date().toISOString();
  writeJson(discardedFile, doc);
  if (!gitPushFiles(['selorecordamos/discarded.json'], 'SeLoRecordamos: registrar candidato descartado')) return false;
  try {
    runGit(['fetch', 'origin', 'main', '--quiet']);
    const confirmed = JSON.parse(runGit(['show', 'origin/main:selorecordamos/discarded.json']));
    return Array.isArray(confirmed.items) && confirmed.items.some(x => String(x && x.id || '') === String(id));
  } catch (_) { return false; }
}
function runGit(args) {
  return cp.execFileSync('git', args, { cwd: repoDir, encoding: 'utf8', stdio: 'pipe' });
}
function gitStatus(args) {
  return cp.spawnSync('git', args, { cwd: repoDir, encoding: 'utf8', stdio: 'pipe' });
}
function readStageJson(stage, repoPath, fallback) {
  const r = gitStatus(['show', `:${stage}:${repoPath}`]);
  if (r.status !== 0 || !String(r.stdout || '').trim()) return fallback;
  try { return JSON.parse(r.stdout); } catch (_) { return fallback; }
}
function cleanInterruptedGitOperation() {
  let gitDir = '';
  try { gitDir = runGit(['rev-parse', '--git-dir']).trim(); } catch (_) { return; }
  const absGitDir = path.resolve(repoDir, gitDir);
  if (fs.existsSync(path.join(absGitDir, 'rebase-merge')) || fs.existsSync(path.join(absGitDir, 'rebase-apply'))) {
    let r = gitStatus(['rebase', '--abort']);
    if (r.status !== 0) gitStatus(['rebase', '--quit']);
  }
  if (fs.existsSync(path.join(absGitDir, 'MERGE_HEAD'))) gitStatus(['merge', '--abort']);
}
function resolveGeneratedStateConflicts() {
  const r = gitStatus(['diff', '--name-only', '--diff-filter=U']);
  if (r.status !== 0) return;
  const unmerged = String(r.stdout || '').split(/\r?\n/).map(x => x.trim()).filter(Boolean);
  if (!unmerged.length) return;
  const unsupported = unmerged.filter(x => x !== 'selorecordamos/telegram-outbox.json');
  if (unsupported.length) throw new Error('Conflictos Git no gestionados automaticamente: ' + unsupported.join(', '));

  const ours = readStageJson(2, 'selorecordamos/telegram-outbox.json', { candidates: [] });
  const theirs = readStageJson(3, 'selorecordamos/telegram-outbox.json', { candidates: [] });
  const merged = new Map();
  for (const c of [...(ours.candidates || []), ...(theirs.candidates || [])]) {
    const id = String(c && c.id || '');
    if (id) merged.set(id, c);
  }
  writeJson(outboxFile, { generated_at: new Date().toISOString(), candidates: [...merged.values()].slice(-200) });
  runGit(['add', 'selorecordamos/telegram-outbox.json']);
  console.log('Conflicto del outbox resuelto automaticamente conservando ambos lados.');
}
function readRemoteOutboxFromGit() {
  try {
    runGit(['fetch', 'origin', 'main', '--quiet']);
    return JSON.parse(runGit(['show', 'origin/main:selorecordamos/telegram-outbox.json']));
  } catch (_) {
    return { candidates: [] };
  }
}
function localTime(value) {
  if (!value) return 'hora desconocida';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return new Intl.DateTimeFormat('es-ES', {
    timeZone: 'Europe/Madrid', day: '2-digit', month: '2-digit', year: 'numeric',
    hour: '2-digit', minute: '2-digit', hour12: false
  }).format(d).replace(',', '');
}
function shortKey(key) {
  let h = 0;
  for (const ch of String(key)) { h = ((h << 5) - h) + ch.charCodeAt(0); h |= 0; }
  return Math.abs(h).toString(36);
}

async function telegram(method, payload = {}) {
  const r = await fetch(api(method), {
    method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(payload)
  });
  const data = await r.json();
  if (!data.ok) throw new Error(`Telegram ${method}: ${JSON.stringify(data)}`);
  return data.result;
}
async function safeAnswerCallbackQuery(id, text) {
  try { await telegram('answerCallbackQuery', { callback_query_id: id, text }); return true; }
  catch (e) { if (!/query is too old|query ID is invalid|response timeout expired/i.test(String(e.message || e))) throw e; return false; }
}
async function safeDeleteMessage(messageId) {
  try { await telegram('deleteMessage', { chat_id: chatId, message_id: messageId }); }
  catch (e) { if (!/message to delete not found|message can't be deleted|message identifier is not specified/i.test(String(e.message || e))) throw e; }
}

async function notifyDelete(cq, ok, text, code) {
  console.log('SR_DELETE_RESULT action=' + String(cq.data || '').split(':')[1] + ' ok=' + (ok ? 'YES' : 'NO') + ' code=' + code);
  let acknowledged = false;
  try { acknowledged = await safeAnswerCallbackQuery(cq.id, text); }
  catch (_) { console.warn('SR_DELETE_CALLBACK_ACK_FAILED'); }
  if (!ok && !acknowledged) {
    try { await telegram('sendMessage', { chat_id: chatId, text }); }
    catch (_) { console.warn('SR_DELETE_NOTICE_FAILED'); }
  }
}

async function handleDelete(cq, msg, action, id) {
  try {
    if (action === 'outdelete') {
      const groups = readJson(outputGroupsFile, {});
      const ids = evaluationMessageIds({
        groupId: id, footerId: msg.message_id, groups,
        deliveries: loadState(assistantDeliveryStateFile).deliveries, shortKey
      });
      if (!ids) {
        await notifyDelete(cq, false, 'No encuentro el grupo completo. No he borrado mensajes; conserva este botón.', 'group_unknown');
        return;
      }
      const result = await deleteEvaluationGroup({ telegram, chatId, messageIds: ids, footerId: msg.message_id });
      if (result.ok) {
        // Keep delivery receipts intact: a deleted evaluation must not be sent again.
        if (groups[id] && Array.isArray(groups[id].message_ids) &&
            Number(groups[id].message_ids.at(-1)) === Number(msg.message_id)) {
          delete groups[id]; writeJsonAtomic(outputGroupsFile, groups);
        }
        await notifyDelete(cq, true, 'Evaluación completa borrada.', result.code);
      } else {
        const old = result.remaining.some(x => x.code === 'not_deletable');
        await notifyDelete(cq, false, old ? 'Borrado incompleto: Telegram impide borrar algún mensaje (límite de 48 h). Puedes borrarlo manualmente.' :
          'Borrado incompleto. Conservamos el botón para que puedas reintentar.', result.code);
      }
      return;
    }
    if (action === 'delete') {
      if (!/^\d{1,30}$/.test(id)) {
        await notifyDelete(cq, false, 'Identificador de candidato inválido. No se ha borrado.', 'invalid_candidate');
        return;
      }
      const persisted = withGitPublishLock(() => recordDiscardedCandidate(id));
      if (!persisted) {
        await notifyDelete(cq, false, 'No se pudo confirmar el descarte en GitHub. No he borrado el mensaje; reintenta.', 'discard_unconfirmed');
        return;
      }
    }
    const result = await deleteTelegramMessage({ telegram, chatId, messageId: msg.message_id });
    const text = result.ok ? (action === 'delete' ? 'Candidato descartado y mensaje borrado.' : 'Mensaje borrado.') :
      (action === 'delete' ? 'Descarte registrado, pero Telegram no ha borrado el mensaje.' : 'Telegram no ha borrado el mensaje.') +
      (result.code === 'not_deletable' ? ' Puede superar 48 horas; bórralo manualmente.' : ' Puedes reintentar.');
    await notifyDelete(cq, result.ok, text, result.code);
  } catch (_) {
    await notifyDelete(cq, false, 'No se pudo completar el borrado. Conserva el botón para reintentar.', 'handler_error');
  }
}

async function sendOutbox() {
  const local = readJson(outboxFile, { generated_at: null, candidates: [] });
  const remote = readRemoteOutboxFromGit();
  const merged = new Map();
  for (const c of [...(remote.candidates || []), ...(local.candidates || [])]) {
    const id = String(c.id || '');
    if (id) merged.set(id, c);
  }
  const sent = readJson(telegramSentFile, {});
  const discarded = new Set((readJson(discardedFile, {items:[]}).items || []).map(x => String(x && x.id || '')));
  const pending = [];
  let index = 1;
  for (const c of merged.values()) {
    const id = String(c.id || '');
    if (!id || sent[id] || discarded.has(id)) continue;
    const visible = `🧠 SELORECORDAMOS · SR${index}\n${c.user || ''} · ${localTime(c.datetime)}\n\n${String(c.text || '').trim()}`;
    try {
      await telegram('sendMessage', {
        chat_id: chatId, text: visible, disable_web_page_preview: true,
        reply_markup: { inline_keyboard: [
          [{ text: '🔗 Abrir original en X', url: c.url }],
          [{ text: '🧠 Evaluar', callback_data: `sr:evaluate:${id}` }, { text: '🗑️ Borrar', callback_data: `sr:delete:${id}` }]
        ] }
      });
      sent[id] = { sent_at: new Date().toISOString() };
      writeJson(telegramSentFile, sent);
      index++;
    } catch (e) {
      console.error(`No se pudo enviar candidato ${id}; queda pendiente:`, e.message || e);
      pending.push(c);
    }
  }
  const mergedIds = [...merged.values()].map(c => String(c.id || '')).filter(Boolean).sort();
  const pendingIds = pending.map(c => String(c.id || '')).filter(Boolean).sort();
  const localIds = (local.candidates || []).map(c => String(c.id || '')).filter(Boolean).sort();
  const needsWrite =
    JSON.stringify(mergedIds) !== JSON.stringify(pendingIds) ||
    JSON.stringify(localIds) !== JSON.stringify(pendingIds);

  if (needsWrite) {
    const next = { generated_at: new Date().toISOString(), candidates: pending };
    writeJson(outboxFile, next);
    gitPushFiles(['selorecordamos/telegram-outbox.json'], 'Actualizar outbox Telegram SeLoRecordamos');
  }
}

function parseAlternatives(item) {
  if (Array.isArray(item.alternatives)) return item.alternatives.map(x => String(x || '').trim()).filter(Boolean).slice(0, 4);
  const text = String(item.telegram_text || item.content || '');
  const matches = [...text.matchAll(/(?:^|\n)([A-D])\)\s*([\s\S]*?)(?=\n\n[A-D]\)|\n\nhttps?:\/\/|$)/g)];
  return matches.map(m => m[2].trim()).slice(0, 4);
}
function findOriginalUrl(item) {
  if (item.original_url) return String(item.original_url);
  const text = String(item.telegram_text || item.content || '');
  const m = text.match(/https:\/\/x\.com\/[^\s]+\/status\/\d+/i);
  if (m) return m[0];
  const id = String(item.request_key || '').match(/^evaluate:(\d+)(?::.*)?$/)?.[1];
  if (id) {
    const q = readJson(requestsFile, { requests: [] });
    const req = (q.requests || []).find(x => String(x.tweet_id || '') === id);
    if (req && req.url) return String(req.url);
  }
  return '';
}
function evaluationHeader(item) {
  const text = String(item.telegram_text || item.content || '').trim().replace(/\n*https:\/\/x\.com\/[^\s]+\/status\/\d+\s*$/i, '').trim();
  const p = text.search(/\n\nPropuestas para CITAR en X:/i);
  if (p >= 0) return text.slice(0, p).trim();
  const a = text.search(/\n\nA\)\s+/);
  if (a >= 0) return text.slice(0, a).trim();
  return text;
}
function readAssistantOutputFromGit() {
  runGit(['fetch', 'origin', 'main', '--quiet']);
  return JSON.parse(runGit(['show', 'origin/main:selorecordamos/assistant-output.json']));
}
async function loadAssistantOutputs() {
  try {
    const r = await fetch(`${assistantOutputUrl}?t=${Date.now()}`, { headers: { 'cache-control': 'no-cache' } });
    if (!r.ok) throw new Error(`assistant-output HTTP ${r.status}`);
    return await r.json();
  } catch (e) {
    console.error('Lectura RAW de assistant-output.json falló; usando Git como respaldo:', e.message || e);
    try { return readAssistantOutputFromGit(); }
    catch (g) { throw new Error(`RAW falló (${e.message || e}) y Git fallback falló (${String(g.stderr || g.message || g).trim()})`); }
  }
}
async function sendAssistantOutputs() {
  const lock = acquireLock(assistantDeliveryLockFile);
  if (!lock) {
    console.log('Otra instancia está entregando assistant-output; este ciclo no compite.');
    return;
  }
  try {
    let data;
    try { data = await loadAssistantOutputs(); }
    catch (e) { console.error('No se pudo leer assistant-output.json:', e.message || e); return; }
    const groups = readJson(outputGroupsFile, {});
    let groupsChanged = false;
    for (const item of data.outputs || []) {
      const key = String(item.request_key || item.id || '');
      if (!key || item.send_to_telegram === false) continue;
      try {
        const alternatives = parseAlternatives(item);
        const originalUrl = findOriginalUrl(item);
        const header = evaluationHeader(item);
        if (!header) throw new Error('cabecera de Telegram vacía');
        const groupId = shortKey(key);
        const steps = [{
          payload: { chat_id: chatId, text: header, disable_web_page_preview: true }
        }];
        for (let i = 0; i < alternatives.length; i++) {
          const alt = alternatives[i];
          const letter = String.fromCharCode(65 + i);
          if (alt.length > 256) throw new Error(`Alternativa ${letter} supera 256 caracteres (${alt.length}).`);
          steps.push({
            payload: {
              chat_id: chatId,
              text: `${letter}) ${alt}`,
              disable_web_page_preview: true,
              reply_markup: { inline_keyboard: [[{ text: `📋 Copiar ${letter}`, copy_text: { text: alt } }]] }
            }
          });
        }
        const footer = [];
        if (originalUrl) footer.push([{ text: '🔗 Abrir original en X', url: originalUrl }]);
        footer.push([{ text: '🗑️ Borrar', callback_data: `sr:outdelete:${groupId}` }]);
        steps.push({
          payload: {
            chat_id: chatId,
            text: 'Acciones:',
            disable_web_page_preview: true,
            reply_markup: { inline_keyboard: footer }
          }
        });

        const result = await deliverAssistantItem({
          key,
          item,
          steps,
          stateFile: assistantDeliveryStateFile,
          legacySentFile: assistantSentFile,
          sendMessage: payload => telegram('sendMessage', payload)
        });
        if (result.status === 'delivered' && result.message_ids.length) {
          groups[groupId] = {
            key,
            message_ids: result.message_ids,
            alternatives,
            original_url: originalUrl,
            delivered_at: new Date().toISOString()
          };
          groupsChanged = true;
        } else if (result.status !== 'delivered') {
          console.error(`Entrega ${key} queda ${result.status}:`, result.error || result.next_retry_at || 'pendiente');
        }
      } catch (error) {
        recordAssistantDeliveryError({
          key,
          item,
          stateFile: assistantDeliveryStateFile,
          error
        });
        console.error(`Salida ${key} inválida para Telegram; las demás continúan:`, error.message || error);
      }
    }
    if (groupsChanged) writeJson(outputGroupsFile, groups);
  } finally {
    lock.release();
  }
}

function gitPushFiles(files, message) {
  try {
    cleanInterruptedGitOperation();
    resolveGeneratedStateConflicts();
    runGit(['add', ...files]);
    const diff = cp.spawnSync('git', ['diff', '--cached', '--quiet'], { cwd: repoDir });
    if (diff.status !== 0) runGit(['commit', '-m', message]);
    try { runGit(['push', 'origin', 'main']); }
    catch (_) { runGit(['pull', '--rebase', '--autostash', 'origin', 'main']); runGit(['push', 'origin', 'main']); }
    console.log('Cambios SLR subidos a GitHub.');
    return true;
  } catch (e) {
    console.error('No se pudieron subir cambios SLR a GitHub:', String(e.stderr || e.message || e).trim());
    return false;
  }
}
function gitPushRequest() { gitPushFiles(['selorecordamos/requests.json'], 'Queue SeLoRecordamos request'); }

function candidateFromEvaluationGroup(msg) {
  const messageId = Number(msg && msg.message_id);
  if (!messageId) return null;
  const groups = readJson(outputGroupsFile, {});
  for (const g of Object.values(groups)) {
    if (!g || !Array.isArray(g.message_ids) || !g.message_ids.map(Number).includes(messageId)) continue;
    const key = String(g.key || '');
    const tweetId = key.match(/^evaluate:(\d+)/)?.[1] || '';
    const q = readJson(requestsFile, { requests: [] });
    const req = (q.requests || []).find(x => String(x.tweet_id || '') === tweetId);
    if (req) return { id: tweetId, user: req.user || null, text: req.text || null, url: req.url || g.original_url || null, datetime: req.datetime || null };
    if (tweetId) return { id: tweetId, user: null, text: null, url: g.original_url || null, datetime: null };
  }
  return null;
}
function candidateFromTelegramMessage(msg) {
  const fromGroup = candidateFromEvaluationGroup(msg);
  if (fromGroup) return fromGroup;
  const text = String(msg && msg.text || '');
  const urlMatch = text.match(/https:\/\/x\.com\/([^\s/]+)\/status\/(\d+)/i);
  if (urlMatch) return { id: urlMatch[2], user: '@' + urlMatch[1], url: urlMatch[0], text: '' };
  const header = text.match(/SELORECORDAMOS\s*·\s*SR\d+\s*\n([^\s·]+)[^\n]*\n\n([\s\S]*)/i);
  if (!header) return null;
  const user = header[1];
  const original = header[2].trim();
  const files = fs.existsSync(candidatesDir) ? fs.readdirSync(candidatesDir).filter(x => x.endsWith('.json')) : [];
  for (const file of files) {
    const c = readJson(path.join(candidatesDir, file), null);
    if (c && String(c.user || '') === user && String(c.text || '').trim() === original) return { id: String(c.id), user: c.user, text: c.text, url: c.url, datetime: c.datetime || null };
  }
  return { id: '', user, text: original, url: '', datetime: null };
}

async function pollOnce(timeoutSeconds = 25) {
  const state = readJson(stateFile, { offset: 0 });
  const url = new URL(api('getUpdates'));
  url.searchParams.set('offset', String(state.offset || 0));
  url.searchParams.set('timeout', String(timeoutSeconds));
  url.searchParams.set('allowed_updates', JSON.stringify(['callback_query', 'message']));
  const r = await fetch(url);
  const data = await r.json();
  if (!data.ok) throw new Error(JSON.stringify(data));
  const queue = readJson(requestsFile, { requests: [] });
  queue.requests ||= [];
  let changed = false;
  for (const update of data.result || []) {
    state.offset = Math.max(Number(state.offset || 0), Number(update.update_id) + 1);
    writeJson(stateFile, state);
    if (update.callback_query) {
      const cq = update.callback_query, msg = cq.message || {};
      if (String((msg.chat || {}).id || '') !== chatId) continue;
      const parts = String(cq.data || '').split(':');
      if (parts[0] !== 'sr' || parts.length < 3) continue;
      const action = parts[1], id = parts[2];
      if (['delete', 'msgdelete', 'outdelete'].includes(action)) { await handleDelete(cq, msg, action, id); continue; }
      if (action === 'evaluate') {
        const c = readJson(path.join(candidatesDir, `${id}.json`), null);
        if (!c) { await safeAnswerCallbackQuery(cq.id, 'No encuentro este candidato.'); continue; }
        if (!queue.requests.some(x => x.type === 'evaluate' && x.tweet_id === id)) {
          queue.requests.push({ created_at: new Date().toISOString(), type: 'evaluate', tweet_id: id, user: c.user, text: c.text, url: c.url, datetime: c.datetime || null });
          queue.requests = queue.requests.slice(-100); changed = true;
        }
        await safeAnswerCallbackQuery(cq.id, '🧠 Candidato enviado para evaluar.');
        await safeDeleteMessage(msg.message_id);
      }
      continue;
    }
    const msg = update.message;
    // Mismo comando en los tres bots. ACK incluso cuando no hay pendientes;
    // no afirmar que la redacción terminó al arrancar una tarea de Windows.
    if (msg && /^\/(?:run|sr_run)(?:@[a-zA-Z0-9_]{5,32})?\s*$/i.test(String(msg.text || '').trim())) {
      if (String((msg.chat || {}).id || '') !== chatId || String((msg.chat || {}).type || '') !== 'private') {
        console.warn('SR_RUN_REJECTED unauthorized chat');
        continue;
      }
      console.log('SR_RUN_RECEIVED update=' + update.update_id);
      let response;
      try {
        const task = cp.spawnSync('schtasks.exe', ['/Run', '/TN', 'SeLoRecordamos-Editorial-Local'], {
          encoding: 'utf8', timeout: 12000, windowsHide: true,
        });
        const output = String(task.stderr || task.stdout || '').trim().slice(0, 180);
        if (task.error) throw task.error;
        if (task.status === 0) {
          response = 'SeLoRecordamos: /run recibido. Windows ha aceptado la solicitud editorial. Si no hay evaluaciones pendientes, no se generarán respuestas nuevas.';
        } else {
          console.error('SR_RUN_SCHTASKS_FAILED status=' + task.status + ' detail=' + output);
          response = 'SeLoRecordamos: no he podido arrancar la tarea Windows (código ' + String(task.status) + '). Revisa editorial-local.log.';
        }
      } catch (error) {
        console.error('SR_RUN_EXCEPTION', error.message || error);
        response = 'SeLoRecordamos: error al solicitar la tarea Windows. Revisa telegram-listener.log.';
      }
      try {
        await telegram('sendMessage', { chat_id: chatId, text: response });
        console.log('SR_RUN_ACK_SENT update=' + update.update_id);
      } catch (error) {
        console.error('SR_RUN_ACK_FAILED update=' + update.update_id, error.message || error);
      }
      continue;
    }
    if (!msg || String((msg.chat || {}).id || '') !== chatId || !msg.reply_to_message || !String(msg.text || '').trim()) continue;
    const c = candidateFromTelegramMessage(msg.reply_to_message);
    if (!c) { console.log(`Mensaje ${msg.message_id} ignorado: la respuesta no apunta a un candidato/evaluación SLR reconocible.`); continue; }
    const key = String(update.update_id);
    if (!queue.requests.some(x => x.type === 'telegram_instruction' && String(x.telegram_update_id) === key)) {
      queue.requests.push({ created_at: new Date().toISOString(), type: 'telegram_instruction', telegram_update_id: update.update_id, telegram_message_id: msg.message_id, tweet_id: c.id || null, user: c.user || null, text: c.text || null, url: c.url || null, datetime: c.datetime || null, instruction: String(msg.text).trim() });
      queue.requests = queue.requests.slice(-100); changed = true;
      await telegram('sendMessage', {
        chat_id: chatId, text: '✅ Instrucciones enviadas.', reply_to_message_id: msg.message_id, allow_sending_without_reply: true,
        reply_markup: { inline_keyboard: [[{ text: '🗑️ Borrar', callback_data: `sr:msgdelete:${update.update_id}` }]] }
      });
    }
  }
  if (changed) { writeJson(requestsFile, queue); gitPushRequest(); }
}
async function pollForever() {
  console.log('SeLoRecordamos Telegram activo. Escuchando botones, instrucciones y salidas...');
  let lastOutboxAttempt = 0;
  while (true) {
    try {
      const now = Date.now();
      if (now - lastOutboxAttempt >= 60000) {
        lastOutboxAttempt = now;
        try { await sendOutbox(); }
        catch (e) { console.error('Error enviando/reintentando outbox:', e.message || e); }
      }
      await sendAssistantOutputs();
      await pollOnce();
    }
    catch (e) { console.error('Error escuchando Telegram:', e.message || e); await sleep(3000); }
  }
}

(async () => {
  const mode = process.argv[2] || 'all';
  if (mode === 'send' || mode === 'all') {
    await sendOutbox();
    await sendAssistantOutputs();
    await pollOnce(0);
  }
  if (mode === 'poll' || mode === 'all') await pollForever();
})().catch(e => { console.error(e.stack || e); process.exit(1); });
