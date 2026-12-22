// Run with: pnpm test  (node --test; Node >= 22.18 strips TS types natively)
import assert from 'node:assert/strict';
import { afterEach, test } from 'node:test';

import { streamPdf } from '../src/lib/pdf-stream.ts';

const realFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = realFetch; });

/** Answers every fetch with `response` and records what was asked. */
function upstream(response) {
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url, headers: new Headers(init.headers) });
    return response;
  };
  return calls;
}

const ask = (headers = {}) => new Request('https://journals.example.org/j/jos/articles/1/pdf', { headers });

test("the API sees the reader's address, not only the web server's", async () => {
  const calls = upstream(new Response('%PDF', { status: 200 }));
  await streamPdf(ask({ 'x-forwarded-for': '203.0.113.7' }), 'http://api/pdf');
  assert.equal(calls[0].url, 'http://api/pdf');
  assert.equal(calls[0].headers.get('x-forwarded-for'), '203.0.113.7');
});

test('streams the PDF with only the headers a reader needs', async () => {
  upstream(new Response('%PDF', { headers: { 'content-type': 'application/pdf', 'cache-control': 'public, max-age=86400', 'x-internal': 'no' } }));
  const res = await streamPdf(ask(), 'http://api/pdf');
  assert.equal(await res.text(), '%PDF');
  assert.equal(res.headers.get('content-type'), 'application/pdf');
  assert.equal(res.headers.get('x-content-type-options'), 'nosniff');
  assert.equal(res.headers.get('x-internal'), null);
});

test('a rate limit or a withdrawal keeps its status; anything else is not found', async () => {
  for (const [from, to] of [[429, 429], [410, 410], [404, 404], [500, 404]]) {
    upstream(new Response('{}', { status: from }));
    assert.equal((await streamPdf(ask(), 'http://api/pdf')).status, to);
  }
});
