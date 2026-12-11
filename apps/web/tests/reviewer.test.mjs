// Helpers from src/lib/reviewer.ts (task P9). Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import {
  appendComment,
  assignmentRow,
  assistantBusy,
  changes,
  dueDays,
  formOf,
  invitationView,
  missingForSubmit,
  paperView,
  pendingFirst,
  readOnly,
  reviewerStatus,
  sortAssignments,
} from '../src/lib/reviewer.ts';

const en = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));

// Contributor data a careless API change could send (leak path 1)
const CANARY = 'Ada Canaryauthor';
const LEAKS = {
  contributors: [{ display_name: CANARY, email: 'ada@canary.org', orcid_id: '0000-0002-9079-593X' }],
  authors: [CANARY],
  submitter: { full_name: CANARY },
  owner_id: 'owner-1',
  declarations: { funding: [{ funder: `${CANARY} Fund` }] },
  cover_letter: `From ${CANARY}`,
  reviewer_suggestions: [{ name: CANARY }],
  original_filename: `${CANARY}.pdf`,
};

test('the invitation keeps only the invitee fields', () => {
  const view = invitationView({
    invited_name: 'Grace', invited_email: 'g@x.org', journal_name: 'J', title: 'On Engines',
    abstract: 'We study engines.', review_days: 21, editor_message: null, ...LEAKS,
  });
  assert.deepEqual(Object.keys(view).sort(), ['abstract', 'editor_message', 'invited_email', 'invited_name', 'journal_name', 'review_days', 'title']);
  assert.ok(!JSON.stringify(view).includes('Canary'));
});

test('the paper keeps only the reviewer schema, files included', () => {
  const view = paperView({
    id: 'a1', alias: 'Reviewer 1', journal_name: 'J', title: 'On Engines', status: 'ACCEPTED', due_at: null, round_open: true,
    abstract: 'We study engines.', keywords: ['engines'], review_guidelines: null,
    review_copy: { id: 'f1', filename: 'eco-v1-review-copy.pdf', size_bytes: 10, media_type: 'application/pdf', original_filename: `${CANARY}.pdf`, uploaded_by: 'owner-1' },
    attachments: [], review: { recommendation: null, comments_to_author: null, confidential_comments: null, answers: {}, submitted_at: null, reviewer_name: 'x' },
    questions: [{ id: 'clarity', text: 'How clear?', scale: 5 }], recommendations: [{ id: 'ACCEPT', name: 'Accept' }],
    assistant_offered: true, ...LEAKS,
  });
  assert.ok(!JSON.stringify(view).includes('Canary'));
  assert.ok(!JSON.stringify(view).includes('owner-1'));
  assert.deepEqual(Object.keys(view.review_copy).sort(), ['filename', 'id', 'media_type', 'size_bytes']);
  assert.equal(view.assistant_offered, true);
  assert.ok(!JSON.stringify(assignmentRow({ id: 'a1', ...LEAKS })).includes('Canary'));
});

test('status and due dates read in the reviewer’s words', () => {
  const status = (row) => en.reviews.status[reviewerStatus(row)];
  assert.equal(status({ status: 'ACCEPTED', round_open: true }), 'In progress');
  assert.equal(status({ status: 'ACCEPTED', round_open: false }), 'Round closed');
  assert.equal(status({ status: 'SUBMITTED', round_open: false }), 'Submitted');
  assert.equal(status({ status: 'CANCELLED', round_open: true }), 'Cancelled by the editor');
  const now = new Date('2026-11-17T22:00:00Z');
  assert.equal(dueDays('2026-11-17T23:59:59Z', now), 0); // "Due today"
  assert.equal(dueDays('2026-11-18T08:00:00Z', now), 1);
  assert.equal(dueDays('2026-11-12T08:00:00Z', now), -5); // "5 days overdue"
  assert.equal(dueDays(null, now), null);
});

test('open reviews come first, soonest due', () => {
  const row = (id, status, due_at, round_open = true) => ({ id, status, due_at, round_open });
  assert.deepEqual(
    sortAssignments([row('done', 'SUBMITTED', '2026-11-01'), row('late', 'ACCEPTED', '2026-12-09'), row('soon', 'ACCEPTED', '2026-11-20')]).map((r) => r.id),
    ['soon', 'late', 'done'],
  );
});

test('autosave sends only what changed, and nothing when nothing did', () => {
  const saved = formOf({ recommendation: null, comments_to_author: 'Good', confidential_comments: null, answers: { clarity: 3 }, submitted_at: null });
  assert.equal(changes(saved, { ...saved, answers: { clarity: 3 } }), null);
  assert.deepEqual(changes(saved, { ...saved, recommendation: 'ACCEPT' }), { recommendation: 'ACCEPT' });
  assert.deepEqual(changes(saved, { ...saved, answers: { clarity: 4 } }), { answers: { clarity: 4 } });
  assert.equal(changes({ ...saved, confidential_comments: null }, { ...saved, confidential_comments: '' }), null);
  assert.equal('submitted_at' in saved, false);
});

test('submitting needs a recommendation; a submitted or closed review is read-only', () => {
  assert.deepEqual(missingForSubmit(formOf(null)), ['recommendation']);
  assert.equal(en.reviews.form.missing.recommendation, 'Choose a recommendation.');
  assert.deepEqual(missingForSubmit({ ...formOf(null), recommendation: 'REJECT' }), []);
  assert.equal(readOnly({ status: 'ACCEPTED', round_open: true }), false);
  assert.equal(readOnly({ status: 'SUBMITTED', round_open: true }), true);
  assert.equal(readOnly({ status: 'ACCEPTED', round_open: false }), true);
});

test('the assistant panel: busy states, order, and copying into the form', () => {
  assert.equal(assistantBusy({ status: 'RUNNING' }), true);
  assert.equal(assistantBusy({ status: 'SUCCESS' }), false);
  assert.equal(assistantBusy(null), false);
  assert.equal(en.reviews.assistant.kinds.major, 'Major issue');
  const c = (id, status) => ({ id, status });
  assert.deepEqual(pendingFirst([c('a', 'kept'), c('b', 'pending'), c('c', 'discarded'), c('d', 'pending')]).map((x) => x.id), ['b', 'd', 'a', 'c']);
  assert.equal(appendComment(null, ' New point '), 'New point');
  assert.equal(appendComment('Mine.\n', 'New point'), 'Mine.\n\nNew point');
});
