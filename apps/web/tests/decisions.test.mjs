// Helpers from src/lib/decisions.ts (task D7). Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createTranslator } from 'next-intl';

import {
  DECISION_TYPES,
  actionFor,
  countsLine,
  defaultDueDate,
  deciderRoles,
  defaultIncluded,
  recommendableTypes,
  reviewsByRound,
  sendableTypes,
} from '../src/lib/decisions.ts';

const messages = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));
const en = messages.decisions;
const t = createTranslator({ locale: 'en', messages, namespace: 'decisions' });

const J = 'journal-a';
const me = (role, id = 'u1', journalId = J) => ({ id, roles: [], memberships: role ? [{ journal_id: journalId, role }] : [] });
const editors = (...ids) => ids.map((user_id) => ({ user_id }));

test('the four types and their labels, as the API catalog has them', () => {
  assert.deepEqual(DECISION_TYPES.map((t) => t.id), ['ACCEPT', 'MINOR_REVISION', 'MAJOR_REVISION', 'REJECT']);
  for (const x of DECISION_TYPES) {
    for (const group of ['types', 'typesInSentence', 'sendAs']) assert.ok(en[group][x.id], `${group}.${x.id}`);
  }
  assert.equal(en.types.MAJOR_REVISION, 'Major revision');
});

test('deciding roles: an EIC of the journal, and the manuscript’s handling editor', () => {
  assert.deepEqual(deciderRoles(me('EDITOR_IN_CHIEF'), J, []), ['EIC']);
  assert.deepEqual(deciderRoles(me('ASSOCIATE_EDITOR'), J, editors('u1')), ['HANDLING_EDITOR']);
  assert.deepEqual(deciderRoles(me('EDITOR_IN_CHIEF'), J, editors('u1')), ['EIC', 'HANDLING_EDITOR']);
  assert.deepEqual(deciderRoles(me('EDITOR_IN_CHIEF', 'u1', 'other'), J, []), []);
  assert.deepEqual(deciderRoles(me('JOURNAL_MANAGER'), J, editors('u2')), []);
  assert.deepEqual(deciderRoles(null, J, editors('u1')), []);
});

test('type → action for the role (decision 1): only the EIC accepts or rejects', () => {
  const he = ['HANDLING_EDITOR'];
  assert.equal(actionFor('MINOR_REVISION', he), 'send');
  assert.equal(actionFor('MAJOR_REVISION', he), 'send');
  assert.equal(actionFor('ACCEPT', he), 'recommend');
  assert.equal(actionFor('REJECT', he), 'recommend');
  for (const t of ['ACCEPT', 'MINOR_REVISION', 'MAJOR_REVISION', 'REJECT']) {
    assert.equal(actionFor(t, ['EIC']), 'send', t);
    assert.equal(actionFor(t, []), null, t);
  }
  assert.deepEqual(sendableTypes(he).map((t) => t.id), ['MINOR_REVISION', 'MAJOR_REVISION']);
  assert.deepEqual(recommendableTypes(he).map((t) => t.id), ['ACCEPT', 'REJECT']);
  assert.deepEqual(recommendableTypes(['EIC', 'HANDLING_EDITOR']), []);
});

test('the due date defaults to 14 days for minor and 60 for major, none otherwise (decision 6)', () => {
  const today = new Date('2026-11-17T22:30:00Z');
  assert.equal(defaultDueDate('MINOR_REVISION', today), '2026-12-01');
  assert.equal(defaultDueDate('MAJOR_REVISION', today), '2027-01-16');
  assert.equal(defaultDueDate('ACCEPT', today), null);
  assert.equal(defaultDueDate('REJECT', today), null);
});

const review = (id, round, alias) => ({ review_id: id, round_number: round, alias });

test('reviews are grouped by round, latest first, and the latest round’s are included by default', () => {
  const reviews = [review('a', 1, 'Reviewer 2'), review('b', 2, 'Reviewer 1'), review('c', 1, 'Reviewer 1')];
  assert.deepEqual(
    reviewsByRound(reviews).map((g) => [g.round, g.reviews.map((r) => r.review_id)]),
    [[2, ['b']], [1, ['c', 'a']]],
  );
  assert.deepEqual(defaultIncluded(reviews), ['b']);
  assert.deepEqual(defaultIncluded([]), []);
});

test('recommendation counts read as a line, most first', () => {
  assert.equal(countsLine({ MAJOR_REVISION: 1, ACCEPT: 2 }, t), '2 Accept · 1 Major revision');
  assert.equal(countsLine({ null: 1 }, t), '1 No recommendation');
  assert.equal(countsLine({ SOMETHING_NEW: 1 }, t), '1 SOMETHING_NEW');
  assert.equal(countsLine({}, t), 'None yet');
});

test('sending asks for a confirmation that names the decision and that it is final', () => {
  const ask = t('confirmSend', { type: t('types.REJECT') });
  assert.match(ask, /Reject/);
  assert.match(ask, /can’t be changed/);
});
