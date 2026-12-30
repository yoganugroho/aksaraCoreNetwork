// The public site's wording helpers (tasks/web-i18n L2), through next-intl's
// own formatter with the English messages. Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createTranslator } from 'next-intl';

import { clip, issnLine, issueText, languageName, languages, summary, textBlocks } from '../src/components/journal-site/format.ts';

const messages = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));
const t = createTranslator({ locale: 'en', messages, namespace: 'site' });
const j = { name: 'Eco', description: null, scope: null, issn_print: '1234-5678', issn_online: '2345-6789', primary_language: 'id', other_languages: ['en'] };

test('ISSNs, print first, worded by the messages', () => {
  assert.equal(issnLine(j, t), 'ISSN 1234-5678 (print) · 2345-6789 (online)');
  assert.equal(issnLine({ ...j, issn_print: null }, t), 'ISSN 2345-6789 (online)');
  assert.equal(issnLine({ ...j, issn_print: null, issn_online: null }, t), '');
});

test('an issue label', () => {
  assert.equal(issueText({ volume: 3, number: '2', year: 2021, title: 'Soils' }, t), 'Vol. 3, No. 2 (2021): Soils');
  assert.equal(issueText({ volume: null, number: 'Special', year: 2020 }, t), 'No. Special (2020)');
});

test('language names in the page language', () => {
  assert.deepEqual(languages(j, 'en'), ['Indonesian', 'English']);
  assert.deepEqual(languages(j, 'id'), ['Indonesia', 'Inggris']);
});

test('the summary falls back to the sentence it is given', () => {
  assert.equal(summary(j, t('summaryFallback', { journal: 'Eco' })), 'Eco, a peer-reviewed journal.');
  assert.equal(summary({ ...j, scope: 'Soil science' }, 'x'), 'Soil science');
});

test('typed lists become lists, everything else stays as typed', () => {
  assert.deepEqual(textBlocks('Covers:\n\n- Soil\n\n• Water\nTypes\n1. Review\n3) Data\n\nA - b\n2020. Old\n\n-5 degrees\n'), [
    { kind: 'text', text: 'Covers:' },
    { kind: 'bullets', items: [{ text: 'Soil' }, { text: 'Water' }] },
    { kind: 'text', text: 'Types' },
    { kind: 'numbers', items: [{ text: 'Review', number: 1 }, { text: 'Data', number: 3 }] },
    { kind: 'text', text: 'A - b\n2020. Old\n\n-5 degrees' },
  ]);
  assert.deepEqual(textBlocks('  '), []);
});

test('long text is cut to the limit, short text is left alone', () => {
  assert.equal(clip('Soil science'), 'Soil science');
  assert.equal(clip('a'.repeat(160)).length, 160);
  assert.equal(clip('a'.repeat(161)), `${'a'.repeat(157)}...`);
});

test('language names in the page language', () => {
  assert.equal(languageName('en', 'en'), 'English');
  assert.equal(languageName('id', 'en'), 'Indonesian');
  assert.equal(languageName('id', 'id'), 'Indonesia');
});
