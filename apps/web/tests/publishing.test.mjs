// Helpers from src/lib/publishing.ts (task PB6). Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createTranslator } from 'next-intl';

import { canRunIssues } from '../src/lib/journalAccess.ts';
import {
  CHECK_ITEMS,
  editableContributors,
  issueLabel,
  move,
  pagesConflict,
  readyToSchedule,
  draftLine,
  translationState,
} from '../src/lib/publishing.ts';

const en = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));
const t = createTranslator({ locale: 'en', messages: en, namespace: 'publishing' });

const J = 'journal-a';
const member = (role, journalId = J) => ({ roles: [], memberships: [{ journal_id: journalId, journal_name: 'A', role }] });

test('managers and editors-in-chief run issues, as the API allows', () => {
  assert.ok(canRunIssues(member('JOURNAL_MANAGER'), J));
  assert.ok(canRunIssues(member('EDITOR_IN_CHIEF'), J));
  assert.ok(canRunIssues({ roles: ['SUPER_ADMIN'], memberships: [] }, J));
  assert.ok(!canRunIssues(member('ASSOCIATE_EDITOR'), J));
  assert.ok(!canRunIssues(member('JOURNAL_MANAGER', 'other'), J));
  assert.ok(!canRunIssues(null, J));
});

test('issue labels', () => {
  assert.equal(issueLabel({ volume: 3, number: '2', year: 2026, title: null }, t), 'Vol. 3, No. 2 (2026)');
  assert.equal(issueLabel({ volume: null, number: 'Special', year: 2026, title: 'Soils' }, t), 'No. Special (2026): Soils');
  assert.equal(issueLabel({ volume: 4, number: null, year: 2027, title: null }, t), 'Vol. 4 (2027)');
});

test('the publish check, in words', () => {
  assert.deepEqual(CHECK_ITEMS, ['title', 'contributor', 'license', 'galley', 'issue', 'translation_approved']);
  assert.deepEqual(Object.keys(en.publishing.check), CHECK_ITEMS);
  assert.equal(en.publishing.check.galley, 'a PDF galley');
});

test('article statuses', () => {
  assert.equal(en.publishing.articleStatus.SCHEDULED, 'Scheduled');
  assert.equal(en.publishing.articleStatus.WITHDRAWN, 'Withdrawn');
});

test('moving an article up or down', () => {
  assert.deepEqual(move(['a', 'b', 'c'], 2, -1), ['a', 'c', 'b']);
  assert.deepEqual(move(['a', 'b', 'c'], 0, 1), ['b', 'a', 'c']);
  assert.deepEqual(move(['a', 'b'], 0, -1), ['a', 'b']); // no move past the ends
  assert.deepEqual(move(['a', 'b'], 1, 1), ['a', 'b']);
});

test('only signed-off papers are ready to schedule', () => {
  const rows = [
    { id: '1', turn: 'publishing', editorial_state: 'IN_PRODUCTION' },
    { id: '2', turn: 'editor', editorial_state: 'IN_PRODUCTION' },
    { id: '3', turn: 'author', editorial_state: 'IN_COPYEDIT' },
  ];
  assert.deepEqual(readyToSchedule(rows).map((r) => r.id), ['1']);
});

test('contributors from the staff detail go back as orcid_ref', () => {
  const [c] = editableContributors([
    {
      given_name: 'Ada',
      family_name: 'Author',
      display_name: 'Ada Author',
      orcid_id: '0000-0002-1825-0097',
      orcid_verified: true,
      credit_roles: ['Writing'],
      is_corresponding: true,
      affiliations: [{ name: 'U', ror_id: null }],
    },
  ]);
  assert.equal(c.orcid_ref, '0000-0002-1825-0097');
  assert.ok(!('orcid_id' in c) && !('orcid_verified' in c));
  assert.deepEqual(c.affiliations, [{ name: 'U', ror_id: null }]);
});

test('pages or an article number, not both', () => {
  assert.equal(pagesConflict({ first_page: '1', last_page: '9', article_number: '' }), false);
  assert.equal(pagesConflict({ first_page: '', last_page: '', article_number: 'e12' }), false);
  assert.equal(pagesConflict({ first_page: '1', last_page: '', article_number: 'e12' }), true);
  assert.match(en.publishing.form.pagesOrNumber, /not both/);
});

test('how a text was written', () => {
  assert.equal(translationState({ machine_translated: false }), 'human');
  assert.equal(translationState(undefined), 'human');
  assert.equal(translationState({ machine_translated: true, approved_at: null }), 'needs-approval');
  assert.equal(translationState({ machine_translated: true, approved_at: '2026-11-18T00:00:00Z' }), 'approved');
  assert.match(en.translation.needsApproval, /not approved/);
});

test('a reference draft in one line', () => {
  const d = {
    position: 1,
    structured: { authors: ['Doe, J.', 'Roe, R.'], title: 'Carbon', container: 'Soil', year: '2020', volume: '1', issue: '2', pages: '1-9' },
    doi: '10.1234/x',
  };
  assert.equal(draftLine(d), 'Doe, J.; Roe, R. · (2020) · Carbon · Soil, 1(2), 1-9 · doi:10.1234/x');
  assert.equal(draftLine({ position: 2, structured: { authors: [], title: 'Only a title', container: null, year: null, volume: null, issue: null, pages: null }, doi: null }), 'Only a title');
});
