// Accent palette for journal public sites (SPEC-journal-setup R8).
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { accentVars, lightContrast } from '../src/components/journal-site/accent.ts';

test('no accent, or a malformed one, keeps the platform colour', () => {
  assert.deepEqual(accentVars(null), {});
  assert.deepEqual(accentVars('green'), {});
});

test('matches the API rule: dark green passes on the light page, yellow does not', () => {
  assert.ok(lightContrast('#1e5631') >= 4.5);
  assert.ok(lightContrast('#ffcc00') < 4.5);
});

test('dark mode shade is lighter than the stored accent', () => {
  const vars = accentVars('#1e3a5f');
  assert.equal(vars['--site-brand'], '#1e3a5f');
  const lightness = (v) => Number(/oklch\(([\d.]+)/.exec(v)[1]);
  assert.ok(lightness(vars['--site-brand-dark']) >= 0.7);
  assert.ok(lightness(vars['--site-brand-hover']) < lightness(vars['--site-brand-dark']));
});
