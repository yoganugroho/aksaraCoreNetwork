// The interface messages (tasks/web-i18n L1). Run with: pnpm test
//
// Every key the code uses is in messages/en.json, and en.json has no key the
// code doesn't use. Keys are read from the source: a translator made with
// useTranslations('ns') or getTranslations('ns') and called as t('key'),
// t.rich('key') or t.has('key'). A key built at runtime, t(`status.${s}`),
// counts as using everything under "ns.status".
// A key in a variable, t(item.label), counts as using all of "ns".
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';

import { keyPaths, withFallback } from '../src/i18n/messages.ts';
import { files, keysIn } from './i18n-keys.mjs';

const ROOT = new URL('..', import.meta.url).pathname;
const en = JSON.parse(readFileSync(join(ROOT, 'messages/en.json'), 'utf8'));

function usedKeys() {
  const exact = new Map(); // key → first file using it
  const prefixes = new Map();
  for (const file of files(join(ROOT, 'src'))) {
    const found = keysIn(readFileSync(file, 'utf8'));
    for (const k of found.exact) if (!exact.has(k)) exact.set(k, file.slice(ROOT.length));
    for (const p of found.prefixes) prefixes.set(p, file.slice(ROOT.length));
  }
  return { exact, prefixes };
}

test('the key reader finds keys with their namespace', () => {
  const source = `
    const t = useTranslations('auth.login');
    const s = await getTranslations("site");
    const g = useTranslations();
    t('title'); t.rich('help', { b: (x) => x }); s("archive"); g('common.save');
    t(\`status.\${state}\`);
  `;
  const found = keysIn(source);
  assert.deepEqual(found.exact.sort(), ['auth.login.help', 'auth.login.title', 'common.save', 'site.archive']);
  assert.deepEqual(found.prefixes, ['auth.login.status']);
});

test('a translator passed in is named by a marker comment', () => {
  const source = `
    // i18n: t = site
    export function issnLine(j, t) { return t('issn', { x: t('issnKind', j) }); }
  `;
  assert.deepEqual(keysIn(source).exact.sort(), ['site.issn', 'site.issnKind']);
});

test('a key in a variable uses its whole namespace', () => {
  const source = `const t = useTranslations('journal.sections'); tabs.map((tab) => t(tab.label));`;
  assert.deepEqual(keysIn(source), { exact: [], prefixes: ['journal.sections'] });
});

test('two translators of the same name each keep their own namespace', () => {
  const source = `
    function A() { const t = useTranslations(); return t('orcid.failed'); }
    function B() { const t = useTranslations('auth'); return t('login.title'); }
  `;
  assert.deepEqual(keysIn(source).exact.sort(), ['auth.login.title', 'orcid.failed']);
});

test('every key the code uses is in en.json', () => {
  const known = new Set(keyPaths(en));
  const { exact } = usedKeys();
  const missing = [...exact].filter(([k]) => !known.has(k)).map(([k, f]) => `${k} (${f})`);
  assert.deepEqual(missing, []);
});

test('en.json has no key the code doesn’t use', () => {
  const { exact, prefixes } = usedKeys();
  const unused = keyPaths(en).filter(
    (k) => !exact.has(k) && ![...prefixes.keys()].some((p) => k === p || k.startsWith(`${p}.`)),
  );
  assert.deepEqual(unused, []);
});

test('a pack is laid over English, key by key', () => {
  const base = { auth: { title: 'Sign in', help: 'Forgot it?' }, nav: { home: 'Home' } };
  const pack = { auth: { title: 'Masuk', help: '  ' }, nav: 'oops', extra: { x: 'y' } };
  assert.deepEqual(withFallback(base, pack), {
    auth: { title: 'Masuk', help: 'Forgot it?' }, // blank falls back
    nav: { home: 'Home' }, // wrong shape ignored
  });
  assert.deepEqual(withFallback(base, null), base);
});
