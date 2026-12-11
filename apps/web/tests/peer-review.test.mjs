// Helpers from src/lib/peer-review.ts (task P8). Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createTranslator } from 'next-intl';

import {
  assignmentActions,
  canReopen,
  closeNeedsReason,
  copyState,
  dueAtFromDate,
  extendDefault,
  inviteWarnings,
  pickRound,
  ratings,
  scanLines,
  sortReviews,
  suggestionGroups,
} from '../src/lib/peer-review.ts';

const messages = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));
const en = messages.peerReview;
const t = createTranslator({ locale: 'en', messages, namespace: 'peerReview.copy' });

const round = (number, extra = {}) => ({ id: `r${number}`, number, closed_at: null, submitted: 0, ...extra });

test('the round shown is the one asked for, else the latest', () => {
  const rounds = [round(1, { closed_at: 'x' }), round(2)];
  assert.equal(pickRound(rounds)?.number, 2);
  assert.equal(pickRound(rounds, 1)?.number, 1);
  assert.equal(pickRound(rounds, 9)?.number, 2);
  assert.equal(pickRound([]), null);
});

test('only the latest round reopens, and only once closed; closing without reviews needs a reason', () => {
  const rounds = [round(1, { closed_at: 'x' }), round(2, { closed_at: 'y' })];
  assert.equal(canReopen(rounds, rounds[1]), true);
  assert.equal(canReopen(rounds, rounds[0]), false);
  assert.equal(canReopen([round(1)], round(1)), false);
  assert.equal(closeNeedsReason({ submitted: 0 }), true);
  assert.equal(closeNeedsReason({ submitted: 2 }), false);
});

test('the review copy: what the editor sees and may do', () => {
  const db = (status, releasable = false) => copyState({ blind_mode: 'DOUBLE_BLIND', review_copy_status: status, releasable });
  assert.equal(copyState({ blind_mode: 'SINGLE_BLIND', review_copy_status: 'NOT_REQUIRED', releasable: true }).confirmable, false);
  assert.deepEqual([db('PENDING').confirmable, db('FAILED').confirmable], [false, false]);
  assert.deepEqual([db('CLEAN').confirmable, db('CLEAN').warnings], [true, false]);
  assert.deepEqual([db('HITS').confirmable, db('HITS').warnings], [true, true]);
  assert.equal(db('NOT_SCANNED').warnings, true);
  assert.equal(db('HITS', true).confirmable, false); // already confirmed
  assert.match(en.copy.states[db('HITS', true).key], /Confirmed/);
  for (const s of ['PENDING', 'FAILED', 'CLEAN', 'HITS', 'NOT_SCANNED']) assert.ok(en.copy.states[db(s).key], s);
});

test('the scan report reads page by page', () => {
  assert.deepEqual(
    scanLines({ hits: [{ page: 3, kind: 'EMAIL', excerpt: 'a@x' }, { page: 1, kind: 'NAME', excerpt: 'Ada' }], pages_without_text: [4, 5] }, t),
    ['Page 1 · Name: “Ada”', 'Page 3 · Email: “a@x”', 'No text on pages 4, 5'],
  );
  assert.deepEqual(scanLines({ hits: [{ page: 2, kind: 'NEW', excerpt: 'x' }], pages_without_text: [7] }, t), ['Page 2 · NEW: “x”', 'No text on page 7']);
  assert.deepEqual(scanLines({ error: 'Broken PDF' }, t), ['Broken PDF']);
  assert.deepEqual(scanLines(null, t), []);
});

test('invitation actions follow the API rules, and none in a closed round', () => {
  assert.deepEqual(assignmentActions({ status: 'INVITED' }, true), ['resend', 'cancel']);
  assert.deepEqual(assignmentActions({ status: 'ACCEPTED' }, true), ['extend', 'cancel']);
  for (const s of ['SUBMITTED', 'DECLINED', 'CANCELLED', 'EXPIRED']) assert.deepEqual(assignmentActions({ status: s }, true), []);
  assert.deepEqual(assignmentActions({ status: 'INVITED' }, false), []);
  assert.equal(en.status.ACCEPTED, 'Reviewing');
});

test('extending offers a week past the later of the due date and today', () => {
  const today = new Date('2026-11-17T10:00:00Z');
  assert.equal(extendDefault('2026-12-01T23:59:59Z', today), '2026-12-08');
  assert.equal(extendDefault('2026-11-01T00:00:00Z', today), '2026-11-24'); // overdue
  assert.equal(extendDefault(null, today), '2026-11-24');
  assert.equal(dueAtFromDate('2026-12-08'), '2026-12-08T23:59:59Z');
});

test('an excluded or declined reviewer gives warnings to confirm; other errors don’t', () => {
  const problem = (status, type, warnings) => ({ response: { status, data: { detail: { type, warnings } } } });
  assert.deepEqual(
    inviteWarnings(problem(409, 'https://aksara.science/errors/confirm-needed', ['The authors asked that this reviewer not be invited.'])),
    ['The authors asked that this reviewer not be invited.'],
  );
  assert.equal(inviteWarnings(problem(409, 'https://aksara.science/errors/already-invited')), null);
  assert.equal(inviteWarnings(problem(422, 'https://aksara.science/errors/author-cannot-review')), null);
  assert.equal(inviteWarnings(new Error('network')), null);
});

test('suggestions split by kind and mark who is already invited', () => {
  const groups = suggestionGroups(
    [
      { kind: 'SUGGESTED', name: 'Sam', email: 'Sam@x.org', reason: null },
      { kind: 'SUGGESTED', name: 'Kim', email: null, reason: null },
      { kind: 'EXCLUDED', name: 'Rival', email: 'rival@x.org', reason: 'Competitor' },
    ],
    [{ invited_email: 'sam@x.org', status: 'INVITED' }, { invited_email: 'rival@x.org', status: 'DECLINED' }],
  );
  assert.deepEqual(groups.suggested.map((s) => [s.name, s.invited]), [['Sam', true], ['Kim', false]]);
  assert.deepEqual(groups.excluded.map((s) => [s.name, s.invited]), [['Rival', false]]);
});

test('reviews: labels, ratings in catalog order, submitted first', () => {
  assert.equal(en.recommendations.MINOR_REVISION, 'Minor revision');
  assert.equal(en.recommendations.none, 'No recommendation yet');
  assert.deepEqual(ratings({ clarity: 3, originality: 5 }).map((r) => [en.questions[r.id], r.score]), [['Originality', 5], ['Clarity', 3]]);
  const r = (alias, round_number, submitted_at) => ({ alias, round_number, submitted_at, reviewer_name: alias });
  assert.deepEqual(
    sortReviews([r('Reviewer 2', 1, 'x'), r('Reviewer 3', 1, null), r('Reviewer 1', 2, 'y'), r('Reviewer 1', 1, 'z')]).map((x) => `${x.round_number}:${x.alias}`),
    ['2:Reviewer 1', '1:Reviewer 1', '1:Reviewer 2', '1:Reviewer 3'],
  );
});
