// The public site's header menu and guidelines excerpt. Labels are keys under
// site.nav in messages/en.json.
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { guidelinesExcerpt, journalNav, journalPath } from '../src/components/journal-site/nav.ts';

const empty = { short_name: 'eco', description: null, scope: null, author_guidelines: null, board: [], indexers: [], has_issues: false };

test('an empty journal has no menu', () => {
  assert.deepEqual(journalNav(empty, '/j/eco'), []);
});

test('the menu lists only sections with content, in page order', () => {
  const j = {
    ...empty,
    description: 'About us',
    author_guidelines: 'Write well.',
    indexers: [{ name: 'DOAJ', url: 'https://doaj.org', logo: null }],
  };
  assert.deepEqual(journalNav(j, '/j/eco'), [
    { label: 'about', href: '/j/eco#about' },
    { label: 'guidelines', href: '/j/eco#guidelines' },
    { label: 'indexing', href: '/j/eco#indexing' },
  ]);
});

test('fees appear after the guidelines once the journal sets an APC', () => {
  const j = { ...empty, author_guidelines: 'x', apc: { intl_amount: 100, intl_currency: 'USD', bank_accounts: [] } };
  assert.deepEqual(journalNav(j, '/j/eco').map((i) => i.label), ['guidelines', 'apc']);
  assert.deepEqual(journalNav({ ...empty, apc: null }, '/j/eco'), []);
});

test('on a custom domain the links start at /', () => {
  const j = { ...empty, scope: 'Ecology', author_guidelines: 'x', board: [{ name: 'Ada' }] };
  assert.deepEqual(
    journalNav(j, '/').map((i) => i.href),
    ['/#scope', '/#guidelines', '/#board'],
  );
  assert.equal(journalPath('https://jae.ac.id/', '/guidelines'), 'https://jae.ac.id/guidelines');
});

test('a journal with a published issue links the current issue and the archive', () => {
  const j = { ...empty, has_issues: true };
  assert.deepEqual(journalNav(j, '/j/eco'), [
    { label: 'currentIssue', href: '/j/eco#current-issue' },
    { label: 'archive', href: '/j/eco/issues' },
  ]);
  // On a custom domain the archive stays on the platform host (relative here: no NEXT_PUBLIC_APP_URL).
  assert.deepEqual(journalNav(j, '/').map((i) => i.href), ['/#current-issue', '/j/eco/issues']);
});

test('the guidelines excerpt is the first paragraph, cut when long', () => {
  assert.deepEqual(guidelinesExcerpt('Short.'), { text: 'Short.', more: false });
  assert.deepEqual(guidelinesExcerpt('First.\n\nSecond.'), { text: 'First.', more: true });
  const long = guidelinesExcerpt('a'.repeat(500), 100);
  assert.equal(long.text.length, 100);
  assert.ok(long.text.endsWith('...') && long.more);
});
