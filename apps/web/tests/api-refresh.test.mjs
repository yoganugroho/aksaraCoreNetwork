// Exercises the real axios 401 → refresh interceptor in src/lib/api.ts
// against a fake adapter (no network). Run with: pnpm test
import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';

import { AxiosError } from 'axios';

import { api } from '../src/lib/api.ts';

// ── Fake backend ──────────────────────────────────────────────────────────
// Access token is "expired" until a refresh succeeds. Each refresh rotates
// the refresh token, so a second concurrent refresh is rejected, like the
// real backend's blacklist-on-use.
let server;

function resetServer({ refreshWorks = true } = {}) {
  server = { accessValid: false, refreshWorks, refreshCalls: 0, rotated: false, calls: [] };
}

function respond(config, status, data = {}) {
  const response = { status, statusText: String(status), data, headers: {}, config, request: {} };
  if (status >= 400) {
    throw new AxiosError(`HTTP ${status}`, 'ERR_BAD_REQUEST', config, {}, response);
  }
  return response;
}

api.defaults.adapter = async (config) => {
  const url = config.url;
  server.calls.push(url);
  await new Promise((r) => setTimeout(r, 5)); // let concurrent requests interleave

  if (url === '/auth/refresh') {
    server.refreshCalls += 1;
    if (!server.refreshWorks || server.rotated) return respond(config, 401);
    server.rotated = true;
    server.accessValid = true;
    return respond(config, 200, { message: 'ok' });
  }
  if (url === '/auth/login') return respond(config, 401);
  return server.accessValid ? respond(config, 200, { url }) : respond(config, 401);
};

function fakeWindow(pathname) {
  globalThis.window = { location: { pathname, href: pathname } };
  return globalThis.window;
}

beforeEach(() => {
  resetServer();
  delete globalThis.window;
});

// ── Tests ─────────────────────────────────────────────────────────────────

test('/auth/me refreshes an expired access token instead of logging out', async () => {
  const res = await api.get('/auth/me');
  assert.equal(res.status, 200);
  assert.equal(server.refreshCalls, 1);
});

test('concurrent 401s share a single refresh', async () => {
  const win = fakeWindow('/dashboard');
  // allSettled: every request finishes inside this test, even on failure
  const results = await Promise.allSettled([
    api.get('/manuscripts'),
    api.get('/journals'),
    api.get('/ai-providers'),
  ]);
  assert.deepEqual(results.map((r) => r.value?.status), [200, 200, 200]);
  assert.equal(server.refreshCalls, 1);
  assert.equal(win.location.href, '/dashboard'); // not bounced to /login
});

test('a failed refresh for /auth/me does not hard-redirect public pages', async () => {
  resetServer({ refreshWorks: false });
  const win = fakeWindow('/register');
  await assert.rejects(api.get('/auth/me'));
  assert.equal(win.location.href, '/register');
});

test('a failed refresh for other requests redirects to /login', async () => {
  resetServer({ refreshWorks: false });
  const win = fakeWindow('/dashboard');
  await assert.rejects(api.get('/manuscripts'));
  assert.equal(win.location.href, '/login');
});

test('a new refresh is attempted after the previous one settled', async () => {
  await api.get('/manuscripts');
  server.accessValid = false; // access token expired again later
  server.rotated = false;
  await api.get('/manuscripts');
  assert.equal(server.refreshCalls, 2);
});

test('login failures are not retried through refresh', async () => {
  await assert.rejects(api.post('/auth/login', {}));
  assert.equal(server.refreshCalls, 0);
});
