// Helpers from src/lib/pool.ts (tasks/pool-connector PC9). Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { AREAS } from '../src/i18n/areas.ts';
import {
  POOL_BADGES,
  arnMessage,
  credentialsProblem,
  dollarsToCents,
  fundedButNotInvited,
  jobProblem,
  parseKeywords,
  poolIsOff,
  poolReviewActions,
  webhookUrl,
} from '../src/lib/pool.ts';

const failed = (status, detail) => ({ response: { status, data: { detail } } });

test('a 404 means the pool is off, so the cards hide', () => {
  assert.equal(poolIsOff(failed(404, 'Not Found')), true);
  assert.equal(poolIsOff(failed(403, 'Forbidden')), false);
  assert.equal(poolIsOff(failed(502, {})), false);
  assert.equal(poolIsOff(new Error('network')), false);
});

test("ARN's {code, message} errors give their message", () => {
  assert.equal(
    arnMessage(failed(502, { code: 'unauthorized', message: 'ARN refused this key.' })),
    'ARN refused this key.',
  );
  assert.equal(arnMessage(failed(422, 'plain string')), null);
  assert.equal(arnMessage(failed(422, { detail: 'problem' })), null);
  assert.equal(arnMessage(undefined), null);
});

test('pasted credentials are checked as the API checks them', () => {
  assert.equal(credentialsProblem('arnk_abcdefgh', 'whsec_abcdefg'), null);
  assert.equal(credentialsProblem('  arnk_abcdefgh\n', ' whsec_abcdefg '), null);
  assert.equal(credentialsProblem('arnk_short', 'whsec_abcdefg'), 'badKey');
  assert.equal(credentialsProblem('whsec_abcdefg', 'arnk_abcdefgh'), 'badKey');
  assert.equal(credentialsProblem('arnk_abc defgh', 'whsec_abcdefg'), 'badKey');
  assert.equal(credentialsProblem('arnk_abcdefgh', 'whsec_short'), 'badSecret');
  assert.equal(credentialsProblem('arnk_abcdefgh', ''), 'badSecret');
});

test("the webhook address is the install's API plus the journal", () => {
  assert.equal(webhookUrl('https://api.example.org/', 'j1'), 'https://api.example.org/pool/webhooks/j1');
  assert.equal(webhookUrl('http://localhost:8000', 'j1'), 'http://localhost:8000/pool/webhooks/j1');
});

test('both settings pages are sent the pool messages', () => {
  assert.ok(AREAS['dashboard/settings'].includes('pool'));
  assert.ok(AREAS['dashboard/journals/[id]/settings'].includes('pool'));
  const messages = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));
  assert.ok(messages.pool.admin.title);
  assert.ok(messages.pool.journal.badKey && messages.pool.journal.badSecret);
});

// ── The round's panel (PC10) ──

test('fees are typed in dollars and sent in cents', () => {
  assert.equal(dollarsToCents('45'), 4500);
  assert.equal(dollarsToCents('45.5'), 4550);
  assert.equal(dollarsToCents(' $45.05 '), 4505);
  assert.equal(dollarsToCents('45.555'), null);
  assert.equal(dollarsToCents('-5'), null);
  assert.equal(dollarsToCents('abc'), null);
  assert.equal(dollarsToCents(''), null);
});

test('keywords: trimmed, blanks dropped, a repeat in any case once', () => {
  assert.deepEqual(parseKeywords(' soil ,  carbon  cycle,, Soil, '), ['soil', 'carbon cycle']);
  assert.deepEqual(parseKeywords(''), []);
});

test('the job form is checked as the API checks it', () => {
  const ok = { field: 'ecology', keywords: 'soil', language: 'en', free: false, fee: '45', days: '21' };
  assert.equal(jobProblem(ok, 2000), null);
  assert.equal(jobProblem({ ...ok, field: '' }, 2000), 'needField');
  assert.equal(jobProblem({ ...ok, keywords: ' , ' }, 2000), 'needKeywords');
  assert.equal(jobProblem({ ...ok, keywords: 'a,b,c,d,e,f' }, 2000), 'tooManyKeywords');
  assert.equal(jobProblem({ ...ok, keywords: 'a,b,c,d,e,A' }, 2000), null);
  assert.equal(jobProblem({ ...ok, fee: 'x' }, 2000), 'badFee');
  assert.equal(jobProblem({ ...ok, fee: '19.99' }, 2000), 'feeBelowFloor');
  assert.equal(jobProblem({ ...ok, fee: '20' }, 2000), null);
  assert.equal(jobProblem({ ...ok, days: '0' }, 2000), 'badDays');
  assert.equal(jobProblem({ ...ok, days: '366' }, 2000), 'badDays');
  assert.equal(jobProblem({ ...ok, days: '2.5' }, 2000), 'badDays');
  assert.equal(jobProblem({ ...ok, language: 'pt-BR' }, 2000), null);
  assert.equal(jobProblem({ ...ok, language: 'English' }, 2000), 'badLanguage');
  assert.equal(jobProblem({ ...ok, language: '' }, 2000), 'badLanguage');
});

test('a free job needs no fee', () => {
  const free = { field: 'ecology', keywords: 'soil', language: 'id', free: true, fee: '', days: '21' };
  assert.equal(jobProblem(free, 2000), null);
  assert.equal(jobProblem({ ...free, free: false }, 2000), 'badFee');
});

test('pool actions: approve or revise a submitted pool review; after the revision, approve or reject', () => {
  const a = { status: 'SUBMITTED', pool_job_id: 'job', revision_reason: null };
  assert.deepEqual(poolReviewActions(a), ['approve', 'revision']);
  assert.deepEqual(poolReviewActions({ ...a, revision_reason: 'More.' }), ['approve', 'reject']);
  assert.deepEqual(poolReviewActions({ ...a, status: 'ACCEPTED', revision_reason: 'More.' }), []);
  assert.deepEqual(poolReviewActions({ ...a, pool_job_id: null }), []);
  assert.deepEqual(poolReviewActions({ status: 'SUBMITTED' }), []);
});

test('a funded job with no invitation in the round is flagged', () => {
  const job = { id: 'job', status: 'FUNDED' };
  assert.equal(fundedButNotInvited(job, []), true);
  assert.equal(fundedButNotInvited(job, [{ pool_job_id: null }, { pool_job_id: 'job' }]), false);
  assert.equal(fundedButNotInvited({ ...job, status: 'AWAITING_FUNDING' }, []), false);
  assert.equal(fundedButNotInvited({ ...job, status: 'ACCEPTED' }, []), true);
  assert.equal(fundedButNotInvited({ ...job, status: 'AWAITING_ACCEPTANCE' }, []), false);
});

test('every job status has a label, and the manuscript pages get the pool messages', () => {
  const messages = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));
  for (const s of Object.keys(POOL_BADGES)) {
    assert.ok(messages.pool.round.status[s], s);
  }
  assert.ok(AREAS['dashboard/manuscripts'].includes('pool'));
});
