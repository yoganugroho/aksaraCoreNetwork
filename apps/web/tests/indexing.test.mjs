// Helpers from src/lib/indexing.ts (tasks/indexing X13, X14). Run with: pnpm test
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { canEditJournal } from '../src/lib/journalAccess.ts';
import {
  badgeState,
  canRetry,
  formFrom,
  latestAttempt,
  oaiBaseUrl,
  oaiSet,
  updateFrom,
} from '../src/lib/indexing.ts';

const J = 'journal-a';
const member = (role) => ({ roles: [], memberships: [{ journal_id: J, journal_name: 'A', role }] });

const SAVED = {
  doi_prefix: '10.5555',
  doi_suffix_pattern: '{short_name}.{n}',
  crossref_depositor_name: 'Eco Press',
  crossref_depositor_email: null,
  crossref_username: 'ecop',
  crossref_password_set: true,
  doaj_api_key_set: false,
  crossref_auto_deposit: true,
  doaj_auto_deposit: false,
};

test('only journal managers and platform admins open the page', () => {
  assert.ok(canEditJournal(member('JOURNAL_MANAGER'), J));
  assert.ok(canEditJournal({ roles: ['SUPER_ADMIN'], memberships: [] }, J));
  assert.ok(!canEditJournal(member('EDITOR_IN_CHIEF'), J));
  assert.ok(!canEditJournal(member('ASSOCIATE_EDITOR'), J));
});

test('saving without touching a secret leaves it out, so the stored one is kept', () => {
  const body = updateFrom(formFrom(SAVED));
  assert.ok(!('crossref_password' in body));
  assert.ok(!('doaj_api_key' in body));
  assert.equal(body.doi_prefix, '10.5555');
  assert.equal(body.crossref_depositor_email, null);
});

test('a replaced secret is sent, a cleared one is null, an empty replace is kept', () => {
  const f = formFrom(SAVED);
  assert.equal(updateFrom({ ...f, crossref_password: { kind: 'replace', value: 'new' } }).crossref_password, 'new');
  assert.equal(updateFrom({ ...f, doaj_api_key: { kind: 'clear' } }).doaj_api_key, null);
  assert.ok(!('crossref_password' in updateFrom({ ...f, crossref_password: { kind: 'replace', value: '' } })));
});

test('blank text fields are sent as null', () => {
  const body = updateFrom({ ...formFrom(SAVED), doi_prefix: '  ', crossref_username: '' });
  assert.equal(body.doi_prefix, null);
  assert.equal(body.crossref_username, null);
});

test('the OAI-PMH address and set', () => {
  assert.equal(oaiBaseUrl('https://api.example.org/'), 'https://api.example.org/oai');
  assert.equal(oaiSet('eco'), 'journal:eco');
});

const attempt = (target, status, created_at) => ({
  id: `${target}-${created_at}`, target, status, created_at,
  doi: null, messages: [], response_log: null, submitted_at: null, finished_at: null,
});

test('the badge follows the latest attempt for each target', () => {
  const rows = [
    attempt('CROSSREF', 'REGISTERED', '2026-11-19T10:00:00Z'),
    attempt('CROSSREF', 'FAILED', '2026-11-19T09:00:00Z'),
    attempt('DOAJ', 'FAILED', '2026-11-19T11:00:00Z'),
  ];
  assert.equal(badgeState(latestAttempt(rows, 'CROSSREF')), 'REGISTERED');
  assert.equal(badgeState(latestAttempt(rows, 'DOAJ')), 'FAILED');
  assert.equal(badgeState(latestAttempt([], 'DOAJ')), 'NOT_SENT');
});

test('submitted reads as pending, and nothing in flight can be retried', () => {
  const submitted = attempt('CROSSREF', 'SUBMITTED', '2026-11-19T10:00:00Z');
  assert.equal(badgeState(submitted), 'PENDING');
  assert.ok(!canRetry(submitted));
  assert.ok(!canRetry(attempt('DOAJ', 'PENDING', '2026-11-19T10:00:00Z')));
  assert.ok(canRetry(attempt('DOAJ', 'FAILED', '2026-11-19T10:00:00Z')));
  assert.ok(canRetry(undefined));
});
