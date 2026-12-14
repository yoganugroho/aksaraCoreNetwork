// Activity page helpers from src/lib/events.ts (SPEC-events R6/R7, task E7).
// Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createTranslator } from 'next-intl';

import { actorLabel, eventSentence, EVENT_TYPE_FILTERS } from '../src/lib/events.ts';
import { canViewActivity } from '../src/lib/journalAccess.ts';

const messages = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));
const t = createTranslator({ locale: 'en', messages, namespace: 'activity' });

const event = (type, overrides = {}) => ({
  id: 'e1',
  seq: 1,
  type,
  occurred_at: '2026-11-11T10:00:00+00:00',
  journal_id: 'j1',
  manuscript_id: null,
  actor: { type: 'USER', id: 'u1', name: 'Ada Manager' },
  payload: { membership_id: 'm1', user_id: 'u2', role: 'ASSOCIATE_EDITOR' },
  payload_names: { user_id: 'Bob Editor' },
  ...overrides,
});

test('membership events read as sentences', () => {
  assert.equal(
    eventSentence(event('journal_access.membership.added'), t),
    'Ada Manager added Bob Editor as associate editor',
  );
  assert.equal(
    eventSentence(event('journal_access.membership.removed'), t),
    'Ada Manager removed Bob Editor as associate editor',
  );
  const forced = event('journal_access.membership.force_removed', {
    payload: { membership_id: 'm1', user_id: 'u2', role: 'JOURNAL_MANAGER' },
  });
  assert.equal(
    eventSentence(forced, t),
    'Ada Manager removed Bob Editor, the journal’s last journal manager (admin override)',
  );
});

test('platform admin events', () => {
  const system = { type: 'SYSTEM', id: null, name: null };
  const e = event('journal_access.platform_admin.granted', { actor: system, payload: { user_id: 'u2' } });
  assert.equal(eventSentence(e, t), 'Bob Editor was made a platform admin');
  assert.equal(
    eventSentence({ ...e, type: 'journal_access.platform_admin.revoked' }, t),
    'Bob Editor is no longer a platform admin',
  );
});

test('journal settings, indexing and pool events read as sentences', () => {
  const say = (type, payload = {}, actor) => eventSentence(event(type, { payload, payload_names: {}, ...(actor ? { actor } : {}) }), t);
  const system = { type: 'SYSTEM', id: null, name: null };
  assert.equal(say('apc.settings.changed', { fields: ['paypal'] }), 'Ada Manager changed the APC and payment details');
  assert.equal(say('indexing.deposit.succeeded', { target: 'CROSSREF' }, system), 'An article was registered with Crossref');
  assert.equal(say('indexing.deposit.failed', { target: 'DOAJ' }, system), 'Sending an article to DOAJ failed');
  assert.equal(say('pool_connector.application.received', { via: 'invitation' }, system), 'A pool reviewer accepted an invitation to apply');
  assert.equal(say('pool_connector.message.handled', { type: 'job.accepted' }, system), 'The reviewer pool: a reviewer accepted a free job');
  assert.equal(say('pool_connector.message.handled', { type: 'a.new.kind' }, system), 'The reviewer pool sent an update');
  assert.equal(say('publishing.issue.published', { issue_id: 'i1' }), 'Ada Manager published an issue');
});

test('unknown types render as their type name', () => {
  assert.equal(eventSentence(event('files.file.uploaded'), t), 'files.file.uploaded');
});

test('missing names and roles degrade instead of failing', () => {
  const e = event('journal_access.membership.added', {
    actor: { type: 'USER', id: 'u1', name: null },
    payload: { membership_id: 'm1', user_id: 'u2', role: 'NEW_ROLE' },
    payload_names: {},
  });
  assert.equal(eventSentence(e, t), 'A former user added a former user as new_role');
  assert.equal(eventSentence({ ...e, payload: {} }, t), 'A former user added a former user as a role');
});

test('actorLabel', () => {
  assert.equal(actorLabel({ type: 'USER', id: 'u', name: 'Ada' }, t), 'Ada');
  assert.equal(actorLabel({ type: 'SYSTEM', id: null, name: null }, t), 'The system');
  assert.equal(actorLabel({ type: 'AGENT', id: 't', name: null }, t), 'An agent');
});

test('the staff filter matches the membership types', () => {
  const staff = EVENT_TYPE_FILTERS.find((f) => f.id === 'staff');
  for (const f of EVENT_TYPE_FILTERS) assert.ok(messages.activity.filters[f.id], f.id);
  assert.ok('journal_access.membership.added'.startsWith(staff.prefix));
  assert.equal(EVENT_TYPE_FILTERS[0].prefix, '');
});

test('canViewActivity: managers, editors-in-chief and platform admins', () => {
  const me = (roles, platform = []) => ({
    roles: platform,
    memberships: roles.map((role) => ({ journal_id: 'j1', role })),
  });
  assert.equal(canViewActivity(me(['JOURNAL_MANAGER']), 'j1'), true);
  assert.equal(canViewActivity(me(['EDITOR_IN_CHIEF']), 'j1'), true);
  assert.equal(canViewActivity(me(['ASSOCIATE_EDITOR']), 'j1'), false);
  assert.equal(canViewActivity(me(['JOURNAL_MANAGER']), 'j2'), false);
  assert.equal(canViewActivity(me([], ['SUPER_ADMIN']), 'j2'), true);
  assert.equal(canViewActivity(null, 'j1'), false);
});
