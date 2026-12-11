// Helpers from src/lib/demo.ts (docs/design/demo-mode.md §6). Run with: pnpm test
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { activeDemoRole, DEMO_DISABLED } from '../src/lib/demo.ts';

const accounts = [
  { role: 'admin', label: 'Site admin', email: 'admin@demo.aksara.science', landing_path: '/dashboard/journal-specs' },
  { role: 'journal_manager', label: 'Journal manager', email: 'manager@demo.aksara.science', landing_path: '/dashboard/journals/x/queue' },
  { role: 'user', label: 'Author & reviewer', email: 'user@demo.aksara.science', landing_path: '/dashboard' },
];

test('the signed-in demo account is found by email, ignoring case', () => {
  assert.equal(activeDemoRole('manager@demo.aksara.science', accounts), 'journal_manager');
  assert.equal(activeDemoRole('User@Demo.Aksara.Science', accounts), 'user');
});

test('any other account, or none, is not a demo role', () => {
  assert.equal(activeDemoRole('someone@example.org', accounts), null);
  assert.equal(activeDemoRole(null, accounts), null);
  assert.equal(activeDemoRole(undefined, accounts), null);
  assert.equal(activeDemoRole('admin@demo.aksara.science', []), null);
});

test('the fallback status shows no demo UI', () => {
  assert.deepEqual(DEMO_DISABLED, {
    enabled: false,
    sample_journal_short_name: null,
    resets_daily: false,
    accounts: [],
  });
});
