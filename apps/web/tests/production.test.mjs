// Helpers from src/lib/production.ts (task T6). Run with: pnpm test
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  can,
  currentGalley,
  inProduction,
  signOffNeedsReason,
  turnKey,
  waitingDays,
} from '../src/lib/production.ts';
import { readFileSync } from 'node:fs';

const en = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));

const view = (over = {}) => ({
  editorial_state: 'IN_PRODUCTION',
  turn: 'editor',
  since: '2026-11-01T00:00:00Z',
  skip: null,
  rounds: [],
  galleys: [],
  proofs: [],
  actions: [],
  ...over,
});

test('production pages show from acceptance to publication', () => {
  for (const s of ['ACCEPTED', 'IN_COPYEDIT', 'IN_PRODUCTION', 'SCHEDULED', 'PUBLISHED']) assert.ok(inProduction(s), s);
  for (const s of ['SUBMITTED', 'AWAITING_DECISION', 'REJECTED', 'WITHDRAWN']) assert.ok(!inProduction(s), s);
});

test('the new states have labels for staff and authors', () => {
  for (const s of ['IN_COPYEDIT', 'IN_PRODUCTION', 'SCHEDULED', 'PUBLISHED']) {
    assert.ok(en.editorial.states[s], s);
    assert.ok(en.states[s], s);
  }
});

test('actions come from the API', () => {
  const v = view({ actions: ['request_proof', 'upload_galley'] });
  assert.ok(can(v, 'upload_galley'));
  assert.ok(!can(v, 'sign_off'));
  assert.ok(!can(null, 'upload_galley'));
});

test('whose turn, said for the reader', () => {
  assert.equal(en.production.turn.author.author, 'Waiting for you');
  assert.equal(turnKey(view({ turn: 'author' }), 'author'), 'author.author');
  assert.equal(en.production.turn.author.staff, 'Waiting for the author');
  assert.equal(turnKey(view({ turn: 'author' }), 'staff'), 'author.staff');
  assert.equal(en.production.turn.editor.author, 'With the editor');
  assert.equal(turnKey(view({ turn: 'editor' }), 'author'), 'editor.author');
  assert.equal(en.production.turn.editor.staff, 'Waiting for the editor');
  assert.equal(turnKey(view({ turn: 'editor' }), 'staff'), 'editor.staff');
  assert.equal(en.production.turn.publishing.staff, 'Ready to schedule in an issue');
  assert.equal(turnKey(view({ turn: 'publishing' }), 'staff'), 'publishing.staff');
  assert.equal(turnKey(view({ turn: null }), 'staff'), null);
});

test('waiting days count whole days', () => {
  const now = new Date('2026-11-18T12:00:00Z');
  assert.equal(waitingDays('2026-11-18T08:00:00Z', now), 0);
  assert.equal(waitingDays('2026-11-11T12:00:00Z', now), 7);
  assert.equal(waitingDays(null, now), null);
});

test('status labels', () => {
  assert.equal(en.production.roundStatus.CHANGES_REQUESTED, 'Changes requested');
  assert.equal(en.production.roundStatus.OPEN, 'Waiting for the author');
  assert.equal(en.production.proofStatus.AUTHOR_APPROVED, 'Approved by the author');
  assert.equal(en.production.proofStatus.SIGNED_OFF, 'Signed off');
});

test('signing off without the author needs a reason', () => {
  const waiting = { id: 'p', status: 'REQUESTED' };
  const approved = { id: 'p', status: 'AUTHOR_APPROVED' };
  assert.ok(signOffNeedsReason(view({ proofs: [waiting], actions: ['sign_off'] })));
  assert.ok(!signOffNeedsReason(view({ proofs: [approved], actions: ['sign_off'] })));
  assert.ok(!signOffNeedsReason(view({ proofs: [{ id: 'old', status: 'SIGNED_OFF' }] })));
});

test('the current galley', () => {
  const galleys = [
    { file_id: 'a', current: false, signed_off: true },
    { file_id: 'b', current: true, signed_off: false },
  ];
  assert.equal(currentGalley(view({ galleys }))?.file_id, 'b');
  assert.equal(currentGalley(view()), null);
});
