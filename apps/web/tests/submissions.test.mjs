// Helpers from src/lib/submissions.ts (task S10). Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import {
  missingComponents,
  moveItem,
  nextStep,
  orcidFormatOk,
  previousStep,
  problemErrors,
  problemType,
  requiredComponents,
  rorFormatOk,
  rorLabel,
  rorQuery,
  stepForError,
  stepOf,
  stepsFor,
  toInput,
  CREDIT_ROLES,
} from '../src/lib/submissions.ts';

const en = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));

test('the Reviewers step appears only when the journal takes suggestions', () => {
  assert.deepEqual(stepsFor({ allow_suggested_reviewers: false }), [
    'start', 'files', 'details', 'authors', 'declarations', 'check',
  ]);
  assert.ok(stepsFor({ allow_suggested_reviewers: true }).includes('reviewers'));
});

test('step navigation', () => {
  const steps = stepsFor({ allow_suggested_reviewers: false });
  assert.equal(stepOf('authors', steps), 'authors');
  assert.equal(stepOf('reviewers', steps), 'start');
  assert.equal(stepOf(null, steps), 'start');
  assert.equal(nextStep('declarations', steps), 'check');
  assert.equal(nextStep('check', steps), null);
  assert.equal(previousStep('start', steps), null);
  assert.equal(previousStep('files', steps), 'start');
});

test('every submit check maps to the step that fixes it', () => {
  const cases = {
    'journal-open': 'start',
    consent: 'start',
    files: 'files',
    'response-to-reviewers': 'files',
    texts: 'details',
    contributors: 'authors',
    'corresponding-author': 'authors',
    declarations: 'declarations',
    license: 'check',
  };
  for (const [check, step] of Object.entries(cases)) {
    assert.equal(stepForError({ check, field: check, message: '' }), step, check);
  }
});

test('field errors without a check id map by their field', () => {
  assert.equal(stepForError({ field: 'texts.en.title', message: '' }), 'details');
  assert.equal(stepForError({ field: 'contributors.0.orcid_id', message: '' }), 'authors');
  assert.equal(stepForError({ field: 'reviewer_suggestions.1.name', message: '' }), 'reviewers');
  assert.equal(stepForError({ field: 'something-else', message: '' }), 'check');
});

test('problem errors and type are read from the response', () => {
  const err = {
    response: {
      data: {
        detail: {
          type: 'https://aksara.science/errors/submission-incomplete',
          errors: [{ check: 'license', field: 'license', message: 'Agree to the license' }],
        },
      },
    },
  };
  assert.equal(problemType(err), 'submission-incomplete');
  assert.equal(problemErrors(err).length, 1);
  assert.deepEqual(problemErrors(new Error('x')), []);
  assert.equal(problemType({ response: { data: { detail: 'plain' } } }), null);
});

test('required files follow the blind mode', () => {
  assert.deepEqual(requiredComponents('SINGLE_BLIND'), ['MANUSCRIPT']);
  assert.deepEqual(missingComponents('DOUBLE_BLIND', [{ component: 'MANUSCRIPT' }]), [
    'BLINDED_MANUSCRIPT',
    'TITLE_PAGE',
  ]);
  assert.deepEqual(missingComponents('SINGLE_BLIND', [{ component: 'MANUSCRIPT' }]), []);
});

test('ORCID iD format and check digit', () => {
  assert.ok(orcidFormatOk('0000-0002-1825-0097'));
  assert.ok(orcidFormatOk('https://orcid.org/0000-0002-1825-0097'));
  assert.ok(orcidFormatOk('0000-0002-1694-233x'));
  assert.ok(!orcidFormatOk('0000-0002-1825-0098'));
  assert.ok(!orcidFormatOk('0000000218250097'));
});

test('ROR id format and checksum', () => {
  for (const ok of ['05dxps055', '042nb2s44', '03vek6s52', 'https://ror.org/05dxps055']) {
    assert.ok(rorFormatOk(ok), ok);
  }
  for (const bad of ['05dxps056', '15dxps055', '05dxpu055', '05dxps05']) {
    assert.ok(!rorFormatOk(bad), bad);
  }
});

test('a saved contributor becomes the PUT body, with orcid_ref', () => {
  const body = toInput({
    id: 'x', position: 1, given_name: 'Ada', family_name: 'L', display_name: 'Ada L',
    email: 'a@example.org', orcid_id: '0000-0002-1825-0097', orcid_verified: true,
    credit_roles: ['software'], is_corresponding: true, confirmation: null, linked: true,
    affiliations: [{ name: 'Caltech', ror_id: '05dxps055' }],
  });
  assert.equal(body.orcid_ref, '0000-0002-1825-0097');
  assert.ok(!('orcid_id' in body) && !('id' in body));
});

test('moving an author up and down', () => {
  assert.deepEqual(moveItem(['a', 'b', 'c'], 2, 0), ['c', 'a', 'b']);
  assert.deepEqual(moveItem(['a', 'b'], 0, -1), ['a', 'b']);
});

test('fourteen CRediT roles, each with a name to read', () => {
  assert.equal(CREDIT_ROLES.length, 14);
  for (const r of CREDIT_ROLES) assert.ok(en.submissions.credit[r.id], r.id);
});

test('state labels, tones and withdrawal', async () => {
  const { stateTone, canWithdraw, authorHref, safeNext } = await import('../src/lib/submissions.ts');
  assert.equal(en.states.UNDER_REVIEW, 'Under review');
  assert.equal(stateTone('REVISION_REQUESTED'), 'warning');
  assert.equal(stateTone('UNDER_REVIEW'), 'info');
  assert.equal(stateTone('ACCEPTED'), 'success');
  for (const s of ['DRAFT', 'SUBMITTED', 'UNDER_REVIEW', 'REVISION_REQUESTED']) assert.ok(canWithdraw(s), s);
  for (const s of ['ACCEPTED', 'REJECTED', 'DESK_REJECTED', 'WITHDRAWN']) assert.ok(!canWithdraw(s), s);
  // M2: never after acceptance (editorial-workflow M2 delta 3)
  for (const s of ['IN_COPYEDIT', 'IN_PRODUCTION', 'SCHEDULED', 'PUBLISHED']) assert.ok(!canWithdraw(s), s);
  assert.equal(authorHref({ id: 'm1', editorial_state: 'DRAFT' }), '/dashboard/submissions/m1/edit');
  assert.equal(authorHref({ id: 'm1', editorial_state: 'UNDER_REVIEW' }), '/dashboard/submissions/m1');
  assert.equal(safeNext('/confirm-authorship?token=x'), '/confirm-authorship?token=x');
  for (const bad of [null, '', 'https://evil.example', '//evil.example', '/\\evil']) assert.equal(safeNext(bad), null);
});

test('rorQuery: collapses spaces and needs two characters, like the server', () => {
  assert.equal(rorQuery('  Cal   tech '), 'Cal tech');
  assert.equal(rorQuery(' a '), null);
  assert.equal(rorQuery(''), null);
});

test('rorLabel: name with the country when ROR gives one', () => {
  assert.equal(rorLabel({ id: '05dxps055', name: 'Caltech', country: 'United States' }), 'Caltech, United States');
  assert.equal(rorLabel({ id: '05dxps055', name: 'Caltech', country: null }), 'Caltech');
});
