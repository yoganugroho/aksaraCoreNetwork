// Helpers from src/lib/sheet-import.ts and the import's strings. Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createTranslator } from 'next-intl';

import { isImported, sourceKey } from '../src/lib/publishing.ts';
import { previewTotals, refusedRows } from '../src/lib/sheet-import.ts';

const en = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));
const t = createTranslator({ locale: 'en', messages: en, namespace: 'publishing.sheetImport' });

const issue = (over) => ({ row: 2, volume: 1, number: '1', year: 2020, title: null, issue_id: null, articles: 1, ...over });

test('totals count new issues, existing ones and articles', () => {
  const p = { issues: [issue({ articles: 3 }), issue({ row: 5, issue_id: 'x', articles: 2 })], errors: [] };
  assert.deepEqual(previewTotals(p), { newIssues: 1, existingIssues: 1, articles: 5 });
});

test('a refused import hands back its rows', () => {
  const rows = [{ row: 4, column: 'title', message: 'Every article needs a title' }];
  assert.deepEqual(refusedRows({ response: { data: { detail: { rows } } } }), rows);
  assert.deepEqual(refusedRows({ response: { data: { detail: 'nope' } } }), []);
  assert.deepEqual(refusedRows(new Error('network')), []);
});

test('imported articles are labelled as imported', () => {
  assert.ok(isImported('SHEET_IMPORT') && isImported('OJS_IMPORT') && !isImported('MANUAL'));
  assert.equal(sourceKey('SHEET_IMPORT'), 'IMPORTED');
  assert.equal(sourceKey('EDITORIAL'), 'EDITORIAL');
  assert.equal(sourceKey('MANUAL'), 'MANUAL');
  assert.equal(createTranslator({ locale: 'en', messages: en, namespace: 'publishing' })('source.IMPORTED'), 'Imported');
});

test('the summary reads well', () => {
  assert.equal(t('summary', { articles: 5, newIssues: 2, existingIssues: 0 }), '5 articles in 2 new issues.');
  assert.equal(t('summary', { articles: 1, newIssues: 0, existingIssues: 1 }), '1 article in 0 new issues and 1 existing issue.');
  assert.equal(t('import', { count: 1 }), 'Import 1 article');
  assert.equal(t('errorsHeading', { count: 3 }), '3 problems to fix');
});
