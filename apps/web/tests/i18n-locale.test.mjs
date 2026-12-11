// Choosing a request's interface language (tasks/web-i18n L2). Run with: pnpm test
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  JOURNAL_HEADER,
  SITE_HOST_HEADER,
  chooseLocale,
  journalHeaders,
  journalShortOf,
} from '../src/i18n/locale.ts';

test('the journal of a public page comes from its path', () => {
  assert.equal(journalShortOf('/j/eco'), 'eco');
  assert.equal(journalShortOf('/j/eco/articles/123'), 'eco');
  assert.equal(journalShortOf('/j/j%C3%BCr/issues'), 'jür');
  assert.equal(journalShortOf('/j/'), null);
  assert.equal(journalShortOf('/dashboard/journals/eco'), null);
  assert.equal(journalShortOf('/login'), null);
});

test('the proxy says which journal, and never passes on what the browser sent', () => {
  const sent = { [JOURNAL_HEADER]: 'forged', [SITE_HOST_HEADER]: 'forged', accept: 'text/html' };
  assert.deepEqual(journalHeaders(sent, '/j/eco/issues', null), {
    accept: 'text/html',
    [JOURNAL_HEADER]: 'eco',
  });
  assert.deepEqual(journalHeaders(sent, '/', 'journal.example.org'), {
    accept: 'text/html',
    [SITE_HOST_HEADER]: 'journal.example.org',
  });
  assert.deepEqual(journalHeaders(sent, '/dashboard', null), { accept: 'text/html' });
});

test("the journal's language when its pack is installed, else English", () => {
  const installed = (l) => ['id', 'pt'].includes(l);
  assert.equal(chooseLocale('id', installed), 'id');
  assert.equal(chooseLocale('pt-BR', installed), 'pt'); // the base language's pack
  assert.equal(chooseLocale('fr', installed), 'en');
  assert.equal(chooseLocale('en', installed), 'en');
  assert.equal(chooseLocale(null, installed), 'en');
  assert.equal(chooseLocale('id', () => false), 'en');
});

test("a person's choice is kept in a cookie the server reads", async () => {
  const { UI_LANGUAGE_COOKIE, uiLanguageCookie, cookieLocale, cookieOutOfStep } = await import('../src/i18n/locale.ts');
  assert.equal(UI_LANGUAGE_COOKIE, 'acn_ui_language');
  assert.equal(uiLanguageCookie('id'), 'acn_ui_language=id; Path=/; Max-Age=31536000; SameSite=Lax');
  assert.equal(uiLanguageCookie(null), 'acn_ui_language=en; Path=/; Max-Age=31536000; SameSite=Lax');
  assert.equal(cookieLocale('theme=dark; acn_ui_language=pt-BR; x=1'), 'pt-BR');
  assert.equal(cookieLocale('theme=dark'), null);
  // The account is the source: out of step when they differ (none means English)
  assert.ok(cookieOutOfStep(null, 'id'));
  assert.ok(cookieOutOfStep('id', null));
  assert.ok(!cookieOutOfStep(null, null));
  assert.ok(!cookieOutOfStep('en', null));
  assert.ok(!cookieOutOfStep('id', 'id'));
});
