// Helpers from src/lib/journal-settings.ts. Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createTranslator } from 'next-intl';

import {
  aiPolicySummary,
  fieldErrors,
  SECTIONS,
  sectionPayload,
} from '../src/lib/journal-settings.ts';

const messages = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));
const t = createTranslator({ locale: 'en', messages, namespace: 'journalSettings.policy' });
const FIELD_LABELS = messages.journalSettings.fields;

const NAMES = {
  METADATA_EXTRACTION: 'Metadata extraction',
  SUBMISSION_CHECK: 'Submission check',
  REVIEW_ASSISTANT: 'Review assistant',
  DECISION_LETTER_DRAFT: 'Decision letter draft',
};

const policy = (p = {}) => ({
  ai_enabled: false,
  allowed_assistants: [],
  allowed_providers: [],
  ai_local_only: false,
  author_disclosure_required: true,
  author_consent_required: false,
  ...p,
});

// The sentences must match ai_policy_summary in
// apps/api/app/journal_setup/service.py (tests/test_journal_public_api.py).

test('AI off', () => {
  assert.deepEqual(aiPolicySummary(policy(), NAMES, t), [
    'This journal does not use AI on submitted manuscripts.',
    'Authors must declare their own use of AI when they submit.',
  ]);
});

test('AI off ignores leftover lists', () => {
  const p = policy({ allowed_assistants: ['REVIEW_ASSISTANT'], allowed_providers: ['openai'] });
  assert.equal(aiPolicySummary(p, NAMES, t)[0], 'This journal does not use AI on submitted manuscripts.');
});

test('AI on with providers and consent, no disclosure', () => {
  const p = policy({
    ai_enabled: true,
    allowed_assistants: ['SUBMISSION_CHECK', 'REVIEW_ASSISTANT'],
    allowed_providers: ['openai', 'anthropic'],
    author_consent_required: true,
    author_disclosure_required: false,
  });
  assert.deepEqual(aiPolicySummary(p, NAMES, t), [
    'AI is used for: Submission check, Review assistant.',
    'Manuscripts may be sent to these AI providers: openai, anthropic.',
    'AI is used on a manuscript only if its author agrees at submission.',
  ]);
});

test('AI on, local only', () => {
  const p = policy({ ai_enabled: true, allowed_assistants: ['REVIEW_ASSISTANT'], ai_local_only: true });
  assert.deepEqual(aiPolicySummary(p, NAMES, t), [
    'AI is used for: Review assistant.',
    "AI runs only on this site's own servers; manuscripts are not sent to outside AI providers.",
    'Authors must declare their own use of AI when they submit.',
  ]);
});

test('an unknown assistant id is shown as the id', () => {
  const p = policy({ ai_enabled: true, allowed_assistants: ['NEW_ONE'], ai_local_only: true });
  assert.equal(aiPolicySummary(p, NAMES, t)[0], 'AI is used for: NEW_ONE.');
});

test('fieldErrors reads the problem errors list', () => {
  const err = {
    response: {
      status: 422,
      data: {
        detail: {
          title: 'Invalid Settings',
          errors: [
            { field: 'issn_print', message: "This ISSN's check digit is wrong" },
            { field: 'publisher', message: 'Required to open for submissions' },
          ],
        },
      },
    },
  };
  assert.deepEqual(fieldErrors(err), {
    issn_print: "This ISSN's check digit is wrong",
    publisher: 'Required to open for submissions',
  });
});

test('fieldErrors reads FastAPI type errors by their last loc', () => {
  const err = {
    response: { status: 422, data: { detail: [{ loc: ['body', 'review_days'], msg: 'Input should be a valid integer' }] } },
  };
  assert.deepEqual(fieldErrors(err), { review_days: 'Input should be a valid integer' });
});

test('fieldErrors is empty for other errors', () => {
  assert.deepEqual(fieldErrors({ response: { status: 403, data: { detail: { title: 'Forbidden' } } } }), {});
  assert.deepEqual(fieldErrors(new Error('Network Error')), {});
  assert.deepEqual(fieldErrors(undefined), {});
});

test('sectionPayload sends the section fields, blank optional text as null', () => {
  const draft = {
    name: 'J', short_name: 'j', description: '', scope: 'S', review_guidelines: '  ',
    publisher: '', issn_print: '', issn_online: '1050-124X', contact_email: '', author_guidelines: '',
    review_days: 30,
  };
  assert.deepEqual(sectionPayload('profile', draft), {
    name: 'J', short_name: 'j', description: null, scope: 'S', review_guidelines: null,
    publisher: null, issn_print: null, issn_online: '1050-124X', contact_email: null, author_guidelines: null,
  });
});

test('a blank name is sent as is, so the API can say why', () => {
  assert.equal(sectionPayload('profile', { name: '' }).name, '');
});

test('every section field has a label, and each field is in one section', () => {
  const all = Object.values(SECTIONS).flatMap((s) => s.fields);
  assert.equal(new Set(all).size, all.length);
  for (const f of [...all, 'open_for_submissions']) assert.ok(FIELD_LABELS[f], f);
  for (const s of Object.keys(SECTIONS)) assert.ok(messages.journalSettings.sections[s] && messages.journalSettings.saveSection[s], s);
});
