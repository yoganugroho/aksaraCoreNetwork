// Submit wizard gating for ?journal= (SPEC-journal-setup R5, SPEC-identity R3).
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { journalSubmitBlock } from '../src/lib/journalSubmit.ts';

const verified = { is_verified: true };
const open = { status: 'ok', journal: { name: 'J Test', open_for_submissions: true } };
const closed = { status: 'ok', journal: { name: 'J Test', open_for_submissions: false } };

test('an open journal and a verified author may continue', () => {
  assert.equal(journalSubmitBlock(open, verified), null);
  assert.equal(journalSubmitBlock({ status: 'loading' }, verified), null);
});

test('closed, unknown and unloadable journals are blocked', () => {
  assert.equal(journalSubmitBlock(closed, verified), 'closed');
  assert.equal(journalSubmitBlock({ status: 'not-found' }, verified), 'not-found');
  assert.equal(journalSubmitBlock({ status: 'error' }, verified), 'error');
});

test('an unverified author cannot submit to an open journal', () => {
  assert.equal(journalSubmitBlock(open, { is_verified: false }), 'unverified');
});
