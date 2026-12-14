// Helpers from src/lib/publisher.ts (the publisher portal). Run with: pnpm test
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { journalHref } from '../src/lib/publisher.ts';

test('a journal with its own domain links there', () => {
  assert.equal(journalHref({ short_name: 'eco', custom_domain: 'eco.example.org' }), 'https://eco.example.org/');
});

test('any other journal links to its built-in page', () => {
  assert.equal(journalHref({ short_name: 'eco', custom_domain: null }), '/j/eco');
  assert.equal(journalHref({ short_name: 'a b', custom_domain: '' }), '/j/a%20b');
});
