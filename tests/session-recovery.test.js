const assert = require('node:assert/strict');
const fs = require('node:fs');
const test = require('node:test');
const vm = require('node:vm');

const original = { access_token: 'expired-access', refresh_token: 'refresh-once', user_kind: 'registered' };
const renewed = { access_token: 'renewed-access', refresh_token: 'renewed-refresh', user_kind: 'registered' };
const reply = (status, body) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
function deferred() {
  let resolve;
  const promise = new Promise(r => { resolve = r; });
  return { promise, resolve };
}
function client(fetch) {
  const storage = new Map([['petmind-session-v1', JSON.stringify(original)]]);
  const context = {
    window: {}, location: { protocol: 'http:', hostname: 'localhost' }, Headers, Blob, fetch,
    localStorage: { getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key) },
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync('api-client.js', 'utf8'), context);
  return { api: new context.window.PetMindAPI('http://api'), storage };
}

test('concurrent unauthorized requests share one token refresh and all recover', async () => {
  let refreshes = 0;
  const { api } = client(async (url, options) => {
    if (url.endsWith('/sessions/refresh')) {
      refreshes++;
      return refreshes === 1 ? reply(200, renewed) : reply(401, { detail: 'refresh token already rotated' });
    }
    return options.headers.get('Authorization') === 'Bearer renewed-access'
      ? reply(200, { ok: true }) : reply(401, { detail: 'expired' });
  });
  const results = await Promise.allSettled([api.cats(), api.consents(), api.summary('cat-1')]);
  assert.deepEqual(results.map(result => result.status), ['fulfilled', 'fulfilled', 'fulfilled']);
  assert.equal(refreshes, 1);
});

test('a delayed unauthorized response reuses the already renewed token', async () => {
  const delayed = deferred();
  let refreshes = 0;
  const { api } = client(async (url, options) => {
    if (url.endsWith('/sessions/refresh')) { refreshes++; return reply(200, renewed); }
    if (options.headers.get('Authorization') === 'Bearer renewed-access') return reply(200, { ok: true });
    if (url.endsWith('/me/consents')) return delayed.promise;
    return reply(401, { detail: 'expired' });
  });
  const pending = api.consents();
  await api.cats();
  delayed.resolve(reply(401, { detail: 'expired' }));
  await pending;
  assert.equal(refreshes, 1);
});

for (const failure of ['network', 'server', 'rate-limit']) {
  test(`session recovery preserves the account after a ${failure} failure`, async () => {
    let guests = 0;
    const { api, storage } = client(async url => {
      if (url.endsWith('/sessions/refresh')) {
        if (failure === 'network') throw new TypeError('Network unavailable');
        return reply(failure === 'server' ? 503 : 429, { detail: 'temporarily unavailable' });
      }
      if (url.endsWith('/sessions/guest')) { guests++; return reply(200, { access_token: 'guest' }); }
      return reply(401, { detail: 'expired' });
    });
    await assert.rejects(api.ensureSession());
    assert.equal(api.tokens.refresh_token, original.refresh_token);
    assert.equal(JSON.parse(storage.get('petmind-session-v1')).user_kind, 'registered');
    assert.equal(guests, 0);
  });
}

test('a revoked refresh token permits a new guest session', async () => {
  const { api } = client(async url => url.endsWith('/sessions/guest')
    ? reply(200, { access_token: 'guest-access', user_kind: 'guest' })
    : reply(401, { detail: 'revoked' }));
  await api.ensureSession();
  assert.equal(api.tokens.access_token, 'guest-access');
});

test('a pending refresh cannot restore credentials after local logout', async () => {
  const delayed = deferred();
  const { api, storage } = client(() => delayed.promise);
  const pending = api.refresh();
  api.saveTokens(null);
  delayed.resolve(reply(200, renewed));
  await pending.catch(() => {});
  assert.equal(api.tokens, null);
  assert.equal(storage.has('petmind-session-v1'), false);
});

test('an old account request is not retried under a newly signed-in account', async () => {
  const delayed = deferred();
  let calls = 0;
  const { api } = client(() => { calls++; return delayed.promise; });
  api.saveTokens({ ...original, user_id: 'account-1' });
  const pending = api.cats();
  api.saveTokens({ ...renewed, user_id: 'account-2' });
  delayed.resolve(reply(401, { detail: 'expired' }));
  await assert.rejects(pending, error => error.status === 409);
  assert.equal(calls, 1);
  assert.equal(api.tokens.user_id, 'account-2');
});

test('refresh can be attempted again after a temporary failure', async () => {
  let attempts = 0;
  const { api } = client(async () => {
    attempts++;
    return attempts === 1 ? reply(503, { detail: 'unavailable' }) : reply(200, renewed);
  });
  await assert.rejects(api.refresh(), error => error.status === 503);
  await api.refresh();
  assert.equal(api.tokens.access_token, 'renewed-access');
  assert.equal(attempts, 2);
});

test('network failure gives a useful message without retrying paid submission or clearing the account',async()=>{
 let calls=0;
 const {api,storage}=client(async()=>{calls++;throw new TypeError('Failed to fetch');});
 await assert.rejects(api.request('/api/v1/analyses',{method:'POST',body:'{}'}),e=>e.status===0&&e.detail==='network_unreachable'&&e.message.includes('未自动重试'));
 assert.equal(calls,1);assert.equal(JSON.parse(storage.get('petmind-session-v1')).access_token,original.access_token);
});
