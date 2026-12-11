// Notification bell helpers from src/lib/notifications.ts (SPEC-notifications
// R6, task B9). Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createTranslator } from 'next-intl';
import { test } from 'node:test';

import {
  TEST_EMAIL_POLL,
  UNREAD_COUNT_POLL,
  badgeText,
  isFinalEmailStatus,
  testEmailResult,
  safeLinkPath,
} from '../src/lib/notifications.ts';

test('safeLinkPath keeps relative app paths', () => {
  for (const path of ['/dashboard', '/dashboard/manuscripts/abc?tab=review#x', '/']) {
    assert.equal(safeLinkPath(path), path);
  }
});

test('safeLinkPath refuses anything that could leave the app', () => {
  for (const path of [
    null,
    undefined,
    '',
    'dashboard',
    '//evil.example.org',
    '/\\evil.example.org',
    'https://evil.example.org',
    'javascript:alert(1)',
    ' /dashboard',
    '/dash\nboard',
  ]) {
    assert.equal(safeLinkPath(path), null, JSON.stringify(path));
  }
});

test('the unread count polls every 60 s and never while the tab is hidden', () => {
  assert.equal(UNREAD_COUNT_POLL.refetchInterval, 60_000);
  assert.equal(UNREAD_COUNT_POLL.refetchIntervalInBackground, false);
});

test('badgeText', () => {
  assert.equal(badgeText(0), '');
  assert.equal(badgeText(undefined), '');
  assert.equal(badgeText(7), '7');
  assert.equal(badgeText(99), '99');
  assert.equal(badgeText(100), '99+');
});

test('test-email polling stops on a final status', () => {
  assert.equal(isFinalEmailStatus('PENDING'), false);
  assert.equal(isFinalEmailStatus(undefined), false);
  for (const s of ['SENT', 'SKIPPED', 'FAILED']) assert.equal(isFinalEmailStatus(s), true);
  assert.ok(TEST_EMAIL_POLL.intervalMs > 0);
  assert.ok(TEST_EMAIL_POLL.giveUpMs >= 30_000);
});

const messages = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));
const te = createTranslator({ locale: 'en', messages, namespace: 'testEmail' });

test('testEmailResult shows each outcome', () => {
  assert.deepEqual(testEmailResult({ email_status: 'SENT' }, false, te), { tone: 'ok', text: 'SENT' });
  assert.deepEqual(testEmailResult({ email_status: 'SKIPPED' }, false, te), {
    tone: 'warn',
    text: 'SKIPPED — SMTP not configured',
  });
  assert.deepEqual(
    testEmailResult({ email_status: 'FAILED', email_last_error: 'SMTPDataError: 554 no' }, false, te),
    { tone: 'error', text: 'FAILED: SMTPDataError: 554 no' },
  );
  assert.deepEqual(testEmailResult({ email_status: 'FAILED', email_last_error: null }, false, te), {
    tone: 'error',
    text: 'FAILED: unknown error',
  });
  assert.deepEqual(testEmailResult({ email_status: 'PENDING' }, false, te), { tone: 'pending', text: 'Sending…' });
  const stuck = testEmailResult({ email_status: 'PENDING' }, true, te);
  assert.equal(stuck.tone, 'warn');
  assert.match(stuck.text, /worker/);
});
