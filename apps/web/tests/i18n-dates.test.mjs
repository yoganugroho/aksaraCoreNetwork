// Dates and numbers through next-intl's formatter (tasks/web-i18n L9), and no
// direct toLocale…/Intl date or number formatting left in the app.
// Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { relative } from 'node:path';
import { test } from 'node:test';
import { createFormatter } from 'next-intl';

import { dateFormatters } from '../src/i18n/dates.ts';
import { DEFAULT_TIME_ZONE, chooseTimeZone, cookieTimeZone, timeZoneCookie } from '../src/i18n/locale.ts';
import { files } from './i18n-keys.mjs';

const ROOT = new URL('..', import.meta.url).pathname;
const at = (locale, timeZone = 'UTC') => dateFormatters(createFormatter({ locale, timeZone }));
const noon = '2026-11-19T12:05:00Z';

test('days and times in the locale and the time zone', () => {
  assert.equal(at('en').day(noon), 'Nov 19, 2026');
  assert.equal(at('en').longDay(noon), 'November 19, 2026');
  assert.equal(at('id').longDay(noon), '19 November 2026');
  assert.equal(at('en').dateTime(noon), 'Nov 19, 2026, 12:05 PM');
  assert.equal(at('en', 'Asia/Jakarta').dateTime(noon), 'Nov 19, 2026, 7:05 PM'); // UTC+7
  assert.equal(at('en').day(null), '—');
  assert.equal(at('en').longDay(null), '');
});

test('months stay UTC; relative times never run ahead of the clock', () => {
  const start = new Date(Date.UTC(2026, 10, 1));
  assert.equal(at('en', 'America/Los_Angeles').month(start), 'November 2026'); // not October
  const now = new Date(noon);
  assert.equal(at('en').relative(new Date(now.getTime() - 5 * 60_000), now), '5 minutes ago');
  assert.equal(at('en').relative(new Date(now.getTime() + 30_000), now), 'now'); // clock skew
});

test('numbers and costs', () => {
  assert.equal(at('en').number(12345), '12,345');
  assert.equal(at('id').number(12345), '12.345');
  assert.equal(at('en').usd(0.01), '$0.0100');
  assert.equal(at('en').oneDecimal(4.5), '4.5');
});

test('the time zone: the cookie when it is a real zone, else UTC', () => {
  assert.equal(chooseTimeZone('Asia/Jakarta'), 'Asia/Jakarta');
  assert.equal(chooseTimeZone('Not/AZone'), DEFAULT_TIME_ZONE);
  assert.equal(chooseTimeZone(undefined), 'UTC');
  assert.equal(timeZoneCookie('Asia/Jakarta'), 'acn_time_zone=Asia%2FJakarta; Path=/; Max-Age=31536000; SameSite=Lax');
  assert.equal(cookieTimeZone('a=1; acn_time_zone=Asia%2FJakarta'), 'Asia/Jakarta');
  assert.equal(cookieTimeZone('a=1'), null);
});

test('no date or number is formatted outside the formatter', () => {
  // Intl.DisplayNames and Intl.ListFormat are names and lists, already given the locale
  const direct = /\.toLocale(?:Date|Time)?String\(|Intl\.(?:DateTimeFormat|NumberFormat|RelativeTimeFormat)\(|\.toFixed\(/;
  const allowed = new Set([
    'src/i18n/locale.ts', // checks a time zone is real, formats nothing
    'src/components/journal-site/accent.ts', // CSS colour values
    'src/components/i18n/TimeZoneSync.tsx', // reads the browser's zone
  ]);
  const wrong = [];
  for (const file of files(`${ROOT}src`)) {
    const path = relative(ROOT, file);
    if (allowed.has(path)) continue;
    const lines = readFileSync(file, 'utf8').split('\n');
    lines.forEach((line, i) => {
      if (direct.test(line) && !/^\s*(\/\/|\*)/.test(line)) wrong.push(`${path}:${i + 1}`);
    });
  }
  assert.deepEqual(wrong, []);
});
