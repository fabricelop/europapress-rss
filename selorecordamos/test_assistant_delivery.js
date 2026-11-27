const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');
const {
  deliverAssistantItem,
  loadState,
  retryDelayMs
} = require('./assistant_delivery');

function fixture() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'slr-delivery-'));
  return {
    dir,
    stateFile: path.join(dir, 'state.json'),
    legacySentFile: path.join(dir, 'sent.json'),
    key: 'evaluate:123',
    item: {
      request_key: 'evaluate:123',
      created_at: '2026-09-30T17:20:00.000Z',
      telegram_text: 'cabecera',
      alternatives: ['a', 'b'],
      original_url: 'https://x.com/example/status/123'
    },
    steps: ['header', 'a', 'b', 'footer'].map(name => ({ payload: { name } }))
  };
}

test('reanuda por el primer paso no confirmado sin duplicar los anteriores', async t => {
  const f = fixture();
  t.after(() => fs.rmSync(f.dir, { recursive: true, force: true }));
  const sent = [];
  let calls = 0;
  const first = await deliverAssistantItem({
    ...f,
    now: () => new Date('2026-09-30T17:30:00.000Z'),
    sendMessage: async payload => {
      calls++;
      if (calls === 3) throw new Error('fallo temporal');
      sent.push(payload.name);
      return { message_id: 100 + calls };
    }
  });
  assert.equal(first.status, 'pending');
  assert.deepEqual(sent, ['header', 'a']);
  assert.equal(loadState(f.stateFile).deliveries[f.item.request_key].next_step, 2);

  const resumed = await deliverAssistantItem({
    ...f,
    now: () => new Date('2026-09-30T17:40:00.000Z'),
    sendMessage: async payload => {
      sent.push(payload.name);
      return { message_id: 200 + sent.length };
    }
  });
  assert.equal(resumed.status, 'delivered');
  assert.deepEqual(sent, ['header', 'a', 'b', 'footer']);

  let duplicateCalls = 0;
  const repeated = await deliverAssistantItem({
    ...f,
    now: () => new Date('2026-09-30T18:00:00.000Z'),
    sendMessage: async () => { duplicateCalls++; return { message_id: 999 }; }
  });
  assert.equal(repeated.status, 'delivered');
  assert.equal(repeated.skipped, true);
  assert.equal(duplicateCalls, 0);
});

test('migra el registro legado y no reenvía una salida ya entregada', async t => {
  const f = fixture();
  t.after(() => fs.rmSync(f.dir, { recursive: true, force: true }));
  fs.writeFileSync(f.legacySentFile, JSON.stringify({ [f.item.request_key]: { sent_at: '2026-09-30T17:00:00.000Z' } }));
  let calls = 0;
  const result = await deliverAssistantItem({
    ...f,
    sendMessage: async () => { calls++; return { message_id: 1 }; }
  });
  assert.equal(result.skipped, true);
  assert.equal(calls, 0);
  assert.equal(loadState(f.stateFile).deliveries[f.item.request_key].migrated_from_legacy, true);
});

test('bloquea un cambio de fuente tras una entrega parcial', async t => {
  const f = fixture();
  t.after(() => fs.rmSync(f.dir, { recursive: true, force: true }));
  let calls = 0;
  await deliverAssistantItem({
    ...f,
    now: () => new Date('2026-09-30T17:30:00.000Z'),
    sendMessage: async () => {
      calls++;
      if (calls === 2) throw new Error('corte');
      return { message_id: 10 };
    }
  });
  const changed = { ...f.item, telegram_text: 'otra versión' };
  const result = await deliverAssistantItem({
    ...f,
    item: changed,
    now: () => new Date('2026-09-30T18:00:00.000Z'),
    sendMessage: async () => ({ message_id: 20 })
  });
  assert.equal(result.status, 'blocked');
  assert.match(result.error, /cambió durante una entrega parcial/);
});

test('el backoff crece y queda limitado', () => {
  assert.equal(retryDelayMs(1), 5000);
  assert.equal(retryDelayMs(2), 10000);
  assert.equal(retryDelayMs(20), 300000);
});

const { deleteTelegramMessage, evaluationMessageIds, deleteEvaluationGroup } = require('./assistant_delivery');
test('Borrar solo confirma una respuesta true o ausencia acreditada de Telegram', async () => {
  const base = {chatId: 'private-test', messageId: 7};
  assert.equal((await deleteTelegramMessage({...base,telegram:async()=>true})).ok,true);
  assert.equal((await deleteTelegramMessage({...base,telegram:async()=>false})).ok,false);
  assert.equal((await deleteTelegramMessage({...base,telegram:async()=>{throw Error('message to delete not found')}})).code,'already_absent');
  assert.equal((await deleteTelegramMessage({...base,telegram:async()=>{throw Error("message can't be deleted")}})).code,'not_deletable');
  assert.equal((await deleteTelegramMessage({...base,telegram:async()=>{throw Error('network timeout')}})).ok,false);
  assert.equal((await deleteTelegramMessage({...base,messageId:0,telegram:async()=>{throw Error('must not call')}})).code,'invalid_message_id');
});
test('recupera grupo de seis mensajes del diario y no acepta otro pie de evaluación', () => {
  const ids=[10,11,12,13,14,15], shortKey=()=> 'group';
  const base={groupId:'group',footerId:15,groups:{},deliveries:{'evaluate:123':{status:'delivered',message_ids:ids}},shortKey};
  assert.deepEqual(evaluationMessageIds(base),ids);
  assert.equal(evaluationMessageIds({...base,footerId:16}),null);
  assert.equal(evaluationMessageIds({...base,groups:{group:{key:'evaluate:456',message_ids:[1,2,15]}}}),null);
  assert.equal(evaluationMessageIds({...base,deliveries:{}}),null);
});
test('Borrar evaluación conserva el pie si falla una alternativa y permite repetir sin error', async () => {
  const ids=[10,11,12,13,14,15], deleted=new Set(), calls=[];
  let fail=true;
  const telegram=async(method,payload)=>{
    assert.equal(method,'deleteMessage'); const id=payload.message_id; calls.push(id);
    if(deleted.has(id))throw Error('message to delete not found');
    if(id===12&&fail)throw Error('network timeout');
    deleted.add(id);return true;
  };
  const base={telegram,chatId:'test',messageIds:ids,footerId:15};
  const first=await deleteEvaluationGroup(base);
  assert.equal(first.ok,false);assert.equal(calls.includes(15),false);
  assert.deepEqual(first.remaining,[{id:12,code:'telegram_error'}]);
  fail=false;calls.length=0;
  assert.equal((await deleteEvaluationGroup(base)).ok,true);
  assert.equal(calls.at(-1),15);assert.equal(deleted.size,6);
});
test('un grupo no identificado no borra el único botón de reintento', async () => {
  let calls=0;
  const result=await deleteEvaluationGroup({telegram:async()=>{calls++;return true},chatId:'test',messageIds:[10,11],footerId:15});
  assert.equal(result.ok,false);assert.equal(calls,0);
});
