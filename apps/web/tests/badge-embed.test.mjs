// Helpers from src/lib/badge-embed.ts. Run with: pnpm test
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { isBadgeUrl, parseBadgeEmbed } from '../src/lib/badge-embed.ts';

test('reads the SCImago widget snippet', () => {
  const html =
    '<a href="https://www.scimagojr.com/journalsearch.php?q=29431&amp;tip=sid&amp;clean=0" title="SCImago Journal &amp; Country Rank"><img border="0" src="https://www.scimagojr.com/journal_img.php?id=29431" alt="SCImago Journal &amp; Country Rank"  /></a>';
  assert.deepEqual(parseBadgeEmbed(html), {
    badgeUrl: 'https://www.scimagojr.com/journal_img.php?id=29431',
    link: 'https://www.scimagojr.com/journalsearch.php?q=29431&tip=sid&clean=0',
  });
});

test('reads the openJR badge snippet', () => {
  const html =
    '<a href="https://openjr.org/journals/inorganic-chemistry" title="Inorganic Chemistry citation impact on openjr.org"><img src="https://openjr.org/journals/inorganic-chemistry/badge.svg" alt="x" width="260" height="162" style="border:0"></a>';
  assert.deepEqual(parseBadgeEmbed(html), {
    badgeUrl: 'https://openjr.org/journals/inorganic-chemistry/badge.svg',
    link: 'https://openjr.org/journals/inorganic-chemistry',
  });
});

test('accepts a bare image URL without a link', () => {
  assert.deepEqual(parseBadgeEmbed('  https://openjr.org/journals/x/badge.svg '), {
    badgeUrl: 'https://openjr.org/journals/x/badge.svg',
    link: null,
  });
});

test('ignores data-src and a non-web href', () => {
  const html = '<a href="javascript:alert(1)"><img data-src="https://evil.example/a.png" src=\'https://openjr.org/b.svg\'></a>';
  assert.deepEqual(parseBadgeEmbed(html), { badgeUrl: 'https://openjr.org/b.svg', link: null });
});

test('refuses images from other hosts or over http', () => {
  assert.deepEqual(parseBadgeEmbed('<img src="https://evil.example/badge.png">'), { error: 'host' });
  assert.deepEqual(parseBadgeEmbed('http://www.scimagojr.com/journal_img.php?id=1'), { error: 'host' });
  assert.equal(isBadgeUrl('https://openjr.org.evil.example/badge.svg'), false);
});

test('reports junk as not found', () => {
  assert.deepEqual(parseBadgeEmbed('hello <b>world</b>'), { error: 'notFound' });
  assert.deepEqual(parseBadgeEmbed(''), { error: 'notFound' });
});
