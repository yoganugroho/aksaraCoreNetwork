// Helpers from src/lib/workflow.ts (task W6). Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createTranslator } from 'next-intl';

import {
  QUEUE_GROUPS,
  canAssignEditors,
  canDeskReview,
  choicesComplete,
  deskActions,
  editorCandidates,
  flagsByGroup,
  mineByDefault,
  queueSections,
  refusalKey,
  submissionCheckAllowed,
  templatesFor,
  timelineEntries,
} from '../src/lib/workflow.ts';

const messages = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));
const en = messages.editorial;
const t = createTranslator({ locale: 'en', messages, namespace: 'timeline' });

const J = 'journal-a';
const me = (role, id = 'u1', journalId = J) => ({ id, roles: [], memberships: [{ journal_id: journalId, role }] });

test('staff state labels speak about the author, not to them', () => {
  assert.equal(en.states.RETURNED_TO_AUTHOR, 'Returned to the author');
  assert.equal(messages.states.RETURNED_TO_AUTHOR, 'Returned to you'); // the author's
  assert.deepEqual(Object.keys(en.states), Object.keys(messages.states));
});

test('queue sections come in the five groups, in order, empty ones included', () => {
  const sections = queueSections({ needs_editor: [{ id: 'a' }], desk_review: [], under_review: [], awaiting_decision: [] });
  assert.deepEqual(sections.map((s) => s.key), QUEUE_GROUPS.map((g) => g.key));
  assert.deepEqual(sections[0].rows, [{ id: 'a' }]);
  assert.deepEqual(sections[4].rows, []); // missing from the response
  for (const g of QUEUE_GROUPS) assert.ok(en.queue.groups[g.key].label && en.queue.groups[g.key].empty, g.key);
});

test('who may assign editors, desk-review, and gets "mine" first', () => {
  assert.equal(canAssignEditors(me('EDITOR_IN_CHIEF'), J), true);
  assert.equal(canAssignEditors(me('JOURNAL_MANAGER'), J), true);
  assert.equal(canAssignEditors(me('ASSOCIATE_EDITOR'), J), false);
  assert.equal(canAssignEditors(me('EDITOR_IN_CHIEF', 'u1', 'other'), J), false);
  assert.equal(canAssignEditors({ id: 'x', roles: ['SUPER_ADMIN'], memberships: [] }, J), true);

  assert.equal(canDeskReview(me('EDITOR_IN_CHIEF'), J, []), true);
  assert.equal(canDeskReview(me('ASSOCIATE_EDITOR'), J, [{ user_id: 'u1' }]), true);
  assert.equal(canDeskReview(me('ASSOCIATE_EDITOR'), J, [{ user_id: 'u2' }]), false);
  assert.equal(canDeskReview(me('JOURNAL_MANAGER'), J, []), false);
  assert.equal(canDeskReview(null, J, []), false);

  assert.equal(mineByDefault(me('ASSOCIATE_EDITOR'), J), true);
  assert.equal(mineByDefault(me('EDITOR_IN_CHIEF'), J), false);
});

test('editor candidates: associate editors and EICs not yet on it, once each, by name', () => {
  const staff = [
    { user: { id: 'b', full_name: 'Bea', email: 'b@x' }, role: 'ASSOCIATE_EDITOR' },
    { user: { id: 'a', full_name: 'Al', email: 'a@x' }, role: 'EDITOR_IN_CHIEF' },
    { user: { id: 'a', full_name: 'Al', email: 'a@x' }, role: 'ASSOCIATE_EDITOR' },
    { user: { id: 'm', full_name: 'Mo', email: 'm@x' }, role: 'JOURNAL_MANAGER' },
    { user: { id: 'c', full_name: 'Cy', email: 'c@x' }, role: 'ASSOCIATE_EDITOR' },
  ];
  assert.deepEqual(editorCandidates(staff, [{ user_id: 'c' }]).map((c) => c.user_id), ['a', 'b']);
});

test('desk actions follow what the API allows, in a fixed order', () => {
  assert.deepEqual(
    deskActions(['desk_reject', 'return', 'send_to_review', 'unknown']).map((a) => a.id),
    ['send_to_review', 'return', 'desk_reject'],
  );
  assert.deepEqual(deskActions(['go_to_decision']).map((a) => a.message), [null]);
  assert.equal(deskActions(['return'])[0].message, 'RETURN');
  assert.deepEqual(deskActions([]), []);
  for (const a of deskActions(['send_to_review', 'return', 'desk_reject', 'go_to_decision'])) {
    assert.ok(en.desk.actions[a.id].label && en.desk.actions[a.id].hint, a.id);
  }
  const templates = [{ id: 't1', kind: 'RETURN' }, { id: 't2', kind: 'DESK_REJECT' }];
  assert.deepEqual(templatesFor(templates, 'RETURN').map((t) => t.id), ['t1']);
});

test('flags group by kind and keep their index; a review needs a choice for each', () => {
  const flags = [
    { group: 'format', message: 'a', evidence: null },
    { group: 'completeness', message: 'b', evidence: null },
    { group: 'format', message: 'c', evidence: 'x' },
  ];
  const groups = flagsByGroup(flags);
  assert.deepEqual(groups.map((g) => g.key), ['completeness', 'format']);
  assert.deepEqual(groups[1].flags.map((x) => x.index), [0, 2]);
  assert.equal(choicesComplete(['keep', 'discard', 'keep'], 3), true);
  assert.equal(choicesComplete(['keep', null, 'keep'], 3), false);
  assert.equal(choicesComplete([], 0), true);
  assert.match(en.check.refusals[refusalKey('no-author-consent')], /consent/);
  assert.equal(en.check.refusals[refusalKey(null)], 'The check didn’t run.');
  assert.equal(refusalKey('a-new-reason'), 'other');
});

test('timeline: staff events by name, author items as given, oldest first', () => {
  const staff = timelineEntries({
    view: 'STAFF',
    items: [
      {
        id: '2', type: 'editorial_workflow.editor.assigned', occurred_at: '2026-11-02T00:00:00Z',
        actor: { type: 'USER', name: 'Eve' }, payload: { is_lead: true }, payload_names: { editor_id: 'Hal' },
      },
      {
        id: '1', type: 'submissions.manuscript.submitted', occurred_at: '2026-11-01T00:00:00Z',
        actor: { type: 'USER', name: 'Ada' }, payload: {}, payload_names: {},
      },
      {
        id: '3', type: 'editorial_workflow.desk_review.started', occurred_at: '2026-11-03T00:00:00Z',
        actor: { type: 'SYSTEM', name: null }, payload: {}, payload_names: {},
      },
      {
        id: '4', type: 'peer_review.round.started', occurred_at: '2026-11-03T01:00:00Z',
        actor: { type: 'USER', name: null }, payload: { number: 2 }, payload_names: {},
      },
    ],
  }, t);
  assert.deepEqual(staff.map((e) => e.text), [
    'Ada submitted the manuscript',
    'Eve assigned Hal as lead editor',
    'Desk review started',
    'A former user started review round 2',
  ]);

  const author = timelineEntries({
    view: 'AUTHOR',
    items: [
      { type: 'editorial_workflow.manuscript.returned', occurred_at: '2026-11-04T00:00:00Z', actor_name: 'Eve' },
      { type: 'submissions.version.opened', occurred_at: '2026-11-04T00:00:01Z', actor_name: null },
      { type: 'a.new.type', occurred_at: '2026-11-05T00:00:00Z', actor_name: null },
      { type: 'another.new.type', occurred_at: '2026-11-06T00:00:00Z', actor_name: 'Eve' },
    ],
  }, t);
  assert.deepEqual(author.map((e) => e.text), [
    'Eve returned the manuscript to the author',
    'A new version was opened',
    'a.new.type',
    'Eve: another.new.type',
  ]);
});

test('timeline: a pool job reads as words, free or paid', () => {
  const item = (id, type, name, payload = {}) => ({
    id, type, occurred_at: `2026-12-14T00:00:0${id}Z`,
    actor: { type: name ? 'USER' : 'SYSTEM', name }, payload, payload_names: {},
  });
  const entries = timelineEntries({
    view: 'STAFF',
    items: [
      item('1', 'pool_connector.job.posted', 'Eve', { free: true }),
      item('2', 'pool_connector.job.posted', null, { free: false }),
      item('3', 'pool_connector.job.confirmed', 'Eve'),
      item('4', 'peer_review.assignment.invited', null),
      item('5', 'pool_connector.invitation.failed', null),
      item('6', 'peer_review.review.submitted', 'Budi'),
    ],
  }, t);
  assert.deepEqual(entries.map((e) => e.text), [
    'Eve posted a free job to the reviewer pool',
    'A job was posted to the reviewer pool',
    'Eve confirmed a reviewer from the pool',
    'A reviewer was invited',
    "A reviewer from the pool couldn't be invited",
    'Budi submitted a review',
  ]);
});

test('timeline: decisions, production and publishing read as words', () => {
  const item = (id, type, name, payload = {}) => ({
    id, type, occurred_at: `2026-12-14T00:00:0${id}Z`,
    actor: { type: name ? 'USER' : 'SYSTEM', name }, payload, payload_names: {},
  });
  const staff = timelineEntries({
    view: 'STAFF',
    items: [
      item('1', 'decisions.decision.sent', 'Eve', { type: 'MINOR_REVISION' }),
      item('2', 'production.copyedit.changes_requested', 'Ada'),
      item('3', 'production.proof.signed_off', 'Eve'),
      item('4', 'publishing.article.published', null),
    ],
  }, t);
  assert.deepEqual(staff.map((e) => e.text), [
    'Eve sent the decision: minor revision',
    'Ada asked for changes to the copyedit',
    'Eve signed off the proofs',
    'The article was published',
  ]);
  // The author's view carries no payload: the decision isn't named
  const author = timelineEntries({
    view: 'AUTHOR',
    items: [{ type: 'decisions.decision.sent', occurred_at: '2026-12-14T00:00:00Z', actor_name: null }],
  }, t);
  assert.deepEqual(author.map((e) => e.text), ['A decision was sent']);
});

test('the check button follows the journal policy', () => {
  assert.equal(submissionCheckAllowed({ ai_enabled: true, allowed_assistants: ['SUBMISSION_CHECK'] }), true);
  assert.equal(submissionCheckAllowed({ ai_enabled: false, allowed_assistants: ['SUBMISSION_CHECK'] }), false);
  assert.equal(submissionCheckAllowed({ ai_enabled: true, allowed_assistants: [] }), false);
  assert.equal(submissionCheckAllowed(null), false);
});
