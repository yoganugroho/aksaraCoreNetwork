// Helpers from src/lib/publisher.ts (the publisher portal). Run with: pnpm test
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { journalHref, otherWebsite } from '../src/lib/publisher.ts';

test('a journal with its own domain links there', () => {
  assert.equal(journalHref({ short_name: 'eco', custom_domain: 'eco.example.org' }), 'https://eco.example.org/');
});

test('any other journal links to its built-in page', () => {
  assert.equal(journalHref({ short_name: 'eco', custom_domain: null }), '/j/eco');
  assert.equal(journalHref({ short_name: 'a b', custom_domain: '' }), '/j/a%20b');
});

test("the footer leaves out a website that is this install's own front page", () => {
  const app = 'https://press.example.org';
  assert.equal(otherWebsite('https://press.example.org', app), null);
  assert.equal(otherWebsite('http://www.press.example.org/', app), null);
  for (const other of ['https://press.example.org/about', 'https://example.org', 'https://not a url', null]) {
    assert.equal(otherWebsite(other, app), other);
  }
  assert.equal(otherWebsite('https://press.example.org', undefined), 'https://press.example.org');
});
