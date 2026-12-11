// Run with: pnpm test  (node --test; Node >= 22.18 strips TS types natively)
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { buildCsp } from '../src/lib/csp.ts';

function directive(csp, name) {
  const found = csp
    .split(';')
    .map((d) => d.trim())
    .find((d) => d === name || d.startsWith(`${name} `));
  return found ?? null;
}

const prod = buildCsp({
  apiUrl: 'https://api.example.org',
  storageUrl: 'https://files.example.org/manuscripts',
  isDev: false,
});

test('allows the cross-origin API for fetch and SSE', () => {
  assert.equal(directive(prod, 'connect-src'), "connect-src 'self' https://api.example.org");
});

test('allows journal branding images from the API', () => {
  assert.equal(directive(prod, 'img-src'), "img-src 'self' blob: data: https://api.example.org");
});

test('allows extra image hosts such as hotlinked indexing badges', () => {
  const csp = buildCsp({ apiUrl: 'https://api.example.org', imgHosts: ['https://openjr.org'], isDev: false });
  assert.equal(directive(csp, 'img-src'), "img-src 'self' blob: data: https://api.example.org https://openjr.org");
});

test('allows the storage origin for the PDF preview iframe', () => {
  assert.equal(directive(prod, 'frame-src'), "frame-src 'self' blob: https://files.example.org");
});

test('production drops unsafe-eval and upgrades insecure requests', () => {
  assert.ok(!directive(prod, 'script-src').includes("'unsafe-eval'"));
  assert.equal(directive(prod, 'upgrade-insecure-requests'), 'upgrade-insecure-requests');
});

test('development keeps unsafe-eval and does not upgrade http://localhost', () => {
  const dev = buildCsp({ apiUrl: 'http://localhost:8000', isDev: true });
  assert.ok(directive(dev, 'script-src').includes("'unsafe-eval'"));
  assert.equal(directive(dev, 'upgrade-insecure-requests'), null);
  assert.equal(directive(dev, 'connect-src'), "connect-src 'self' http://localhost:8000");
  assert.equal(directive(dev, 'frame-src'), "frame-src 'self' blob:");
});

test('ignores an unparseable URL instead of emitting garbage', () => {
  const csp = buildCsp({ apiUrl: 'not a url', storageUrl: '', isDev: false });
  assert.equal(directive(csp, 'connect-src'), "connect-src 'self'");
});

test('keeps clickjacking and plugin protections', () => {
  assert.equal(directive(prod, 'frame-ancestors'), "frame-ancestors 'none'");
  assert.equal(directive(prod, 'object-src'), "object-src 'none'");
});
