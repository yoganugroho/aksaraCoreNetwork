// Helpers from src/lib/ojs-import.ts (tasks/ojs-import OI9). Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createTranslator } from 'next-intl';

import {
  articleRows,
  canConfirm,
  canEditFills,
  confirmBlocker,
  doiLinksLine,
  emptyFills,
  fillsBody,
  fillsFrom,
  isWorking,
  notImportedRows,
  summaryLine,
} from '../src/lib/ojs-import.ts';

const messages = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));
const t = createTranslator({ locale: 'en', messages, namespace: 'ojsImport' });

const CC = 'https://creativecommons.org/licenses/by/4.0/';
const run = (status, report = {}) => ({ id: 'r1', status, report, fills: {} });

test('a run is polled while the worker has it', () => {
  for (const s of ['PARSING', 'IMPORTING', 'CHECKING']) assert.ok(isWorking(s), s);
  for (const s of ['READY', 'DONE', 'FAILED']) assert.ok(!isWorking(s), s);
  assert.equal(messages.ojsImport.status.PARSING, 'Reading the export');
  assert.equal(messages.ojsImport.status.DONE, 'Imported');
});

test('confirm only for a ready run without problems', () => {
  assert.ok(canConfirm(run('READY', { can_confirm: true })));
  assert.ok(!canConfirm(run('READY', { can_confirm: false })));
  assert.ok(!canConfirm(run('DONE', { can_confirm: true })));
  assert.equal(
    confirmBlocker(run('READY', { can_confirm: false, summary: { problems: 2 } }), t),
    'Fix the 2 problems in OJS and upload the export again.',
  );
  assert.equal(confirmBlocker(run('READY', { can_confirm: true }), t), null);
  assert.equal(confirmBlocker(run('READY', { can_confirm: false, summary: { problems: 1 } }), t), 'Fix the 1 problem in OJS and upload the export again.');
  assert.ok(canEditFills(run('READY')));
  assert.ok(!canEditFills(run('IMPORTING')));
});

test('the summary reads as one line', () => {
  assert.equal(
    summaryLine({ articles: { import: 47, update: 1, unchanged: 2 }, problems: 0 }, t),
    '47 to import · 1 to update · 2 unchanged',
  );
  assert.equal(summaryLine({ articles: { problem: 1, import: 3 }, problems: 1 }, t), '3 to import · 1 with problems');
  assert.equal(summaryLine({}, t), '');
});

test('what was left out, with its labels, zeros dropped', () => {
  assert.deepEqual(notImportedRows({ issue_cover: 5, older_publication: 0, non_pdf_galley: 1 }, t), [
    { kind: 'issue_cover', label: 'Issue covers', count: 5 },
    { kind: 'non_pdf_galley', label: 'Galleys that aren’t PDFs', count: 1 },
  ]);
});

test('article rows flatten the issues and keep their issue', () => {
  const report = {
    issues: [
      { ojs_id: '1', volume: 1, number: '1', year: 2021, articles: [{ ojs_id: '101', action: 'import' }] },
      { ojs_id: '2', volume: 1, number: '2', year: 2021, articles: [{ ojs_id: '111', action: 'problem' }] },
    ],
  };
  const rows = articleRows(report, t);
  assert.deepEqual(rows.map((r) => [r.ojs_id, r.issueLabel]), [
    ['101', 'Vol. 1 No. 1 (2021)'],
    ['111', 'Vol. 1 No. 2 (2021)'],
  ]);
});

test('fills round-trip between the stored shape and the form', () => {
  const stored = {
    license_defaults: [{ from_year: 2020, to_year: 2022, license_url: CC, by: 'u', at: 't' }],
    articles: {
      105: { license_url: { value: CC, by: 'u', at: 't' } },
      102: { affiliations: [{ author: 2, from: 'A; B', into: ['A', 'B'], by: 'u', at: 't' }] },
    },
  };
  const form = fillsFrom(stored);
  assert.deepEqual(form.defaults, [{ from_year: '2020', to_year: '2022', license_url: CC }]);
  assert.deepEqual(fillsBody(form), {
    license_defaults: [{ from_year: 2020, to_year: 2022, license_url: CC }],
    articles: {
      102: { affiliations: [{ author: 2, from: 'A; B', into: ['A', 'B'] }] },
      105: { license_url: CC },
    },
  });
});

test('blank rows and fields are left out of the body', () => {
  const form = emptyFills();
  form.defaults.push({ from_year: '', to_year: '', license_url: '' });
  form.articles.push({ ojs_id: '105', license_url: ' ', article_type: 'Review', splits: [{ author: '', from: '', into: '' }] });
  form.articles.push({ ojs_id: '', license_url: CC, article_type: '', splits: [] });
  assert.deepEqual(fillsBody(form), { license_defaults: [], articles: { 105: { article_type: 'Review' } } });
});

test('a split takes one affiliation per line', () => {
  const form = emptyFills();
  form.articles.push({
    ojs_id: '102',
    license_url: '',
    article_type: '',
    splits: [{ author: '2', from: 'A; B', into: 'A\n B \n\n' }],
  });
  assert.deepEqual(fillsBody(form).articles['102'].affiliations, [{ author: 2, from: 'A; B', into: ['A', 'B'] }]);
});

test('the DOI-link result reads as one line', () => {
  assert.equal(
    doiLinksLine({
      queued: [{ ojs_id: '1', doi: 'a', attempt_id: 'x' }],
      skipped: [
        { ojs_id: '2', doi: 'b', reason: 'already updated' },
        { ojs_id: '3', doi: 'c', reason: 'in progress' },
      ],
      other_prefix: [{ ojs_id: '4', doi: 'd' }],
    }, t),
    '1 sent to Crossref · 1 still on their way · 1 already updated · 1 with another prefix, not sent',
  );
  assert.equal(doiLinksLine({ queued: [], skipped: [], other_prefix: [] }, t), '0 sent to Crossref');
});
