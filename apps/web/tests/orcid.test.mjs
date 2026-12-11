// Helpers from src/lib/orcid.ts. Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { orcidMessage, orcidStartUrl } from '../src/lib/orcid.ts';

const en = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));
const text = (m) => en.orcid[m.outcome];

test('each outcome the API redirects with has a sentence', () => {
  for (const outcome of ['failed', 'taken', 'linked']) {
    const m = orcidMessage(outcome);
    assert.ok(m && text(m).length > 10, outcome);
  }
  assert.equal(orcidMessage('failed').tone, 'danger');
  assert.equal(orcidMessage('taken').tone, 'danger');
  assert.equal(orcidMessage('linked').tone, 'success');
});

test('no parameter or an unknown one shows nothing', () => {
  assert.equal(orcidMessage(null), null);
  assert.equal(orcidMessage(''), null);
  assert.equal(orcidMessage('<script>'), null);
  assert.equal(orcidMessage('pending'), null); // sign-in with ORCID was dropped
});

test('ORCID is never offered as a way to sign in', () => {
  assert.doesNotMatch(JSON.stringify(en.auth), /ORCID/);
});

test('the start URL goes to the API, with no sign-in intent', () => {
  assert.equal(orcidStartUrl('http://localhost:8000'), 'http://localhost:8000/auth/orcid/login');
  assert.equal(orcidStartUrl('https://api.example.org/'), 'https://api.example.org/auth/orcid/login');
});
