// Which messages reach the browser (tasks/web-i18n, before L5). Client
// components get the shared namespaces from the root layout, plus their
// area's from the area's layout; nothing else is sent. Run with: pnpm test
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';
import { test } from 'node:test';

import { AREAS, SERVER_ONLY, SHARED, areaOf, pick } from '../src/i18n/areas.ts';
import { files, keysIn } from './i18n-keys.mjs';

const ROOT = new URL('..', import.meta.url).pathname;
const isClient = (source) => /^\s*['"]use client['"]/.test(source);
const namespaces = (source) => {
  const { exact, prefixes } = keysIn(source);
  return new Set([...exact, ...prefixes].map((k) => k.split('.')[0]));
};

test('pick keeps only the namespaces asked for', () => {
  const all = { common: { a: 'A' }, site: { nav: { about: 'About' }, x: 'X' }, auth: { b: 'B' } };
  assert.deepEqual(pick(all, ['common', 'site']), { common: { a: 'A' }, site: all.site });
  assert.deepEqual(pick(all, ['nope']), {});
});

test('a page belongs to the deepest area above it', () => {
  assert.equal(areaOf('src/app/dashboard/settings/page.tsx'), 'dashboard/settings');
  assert.equal(areaOf('src/app/dashboard/journals/[id]/site/page.tsx'), 'dashboard/journals/[id]/site');
  assert.equal(areaOf('src/app/login/page.tsx'), null);
});

test('every area has a layout that gives its messages', () => {
  for (const area of Object.keys(AREAS)) {
    const layout = join(ROOT, 'src/app', area, 'layout.tsx');
    assert.ok(existsSync(layout), `${area} needs a layout.tsx`);
    assert.match(readFileSync(layout, 'utf8'), new RegExp(`<AreaMessages area="${area.replace(/[[\]()]/g, '\\$&')}"`));
  }
});

test("a client page uses only the shared namespaces and its area's", () => {
  const wrong = [];
  for (const file of files(join(ROOT, 'src/app'))) {
    const source = readFileSync(file, 'utf8');
    if (!isClient(source)) continue;
    const path = relative(ROOT, file);
    const allowed = new Set([...SHARED, ...(AREAS[areaOf(path)] ?? [])]);
    for (const ns of namespaces(source)) if (!allowed.has(ns)) wrong.push(`${path}: ${ns}`);
  }
  assert.deepEqual(wrong, []);
});

test('a client component uses only namespaces some layout sends', () => {
  const sent = new Set([...SHARED, ...Object.values(AREAS).flat()]);
  const wrong = [];
  for (const file of files(join(ROOT, 'src/components'))) {
    const source = readFileSync(file, 'utf8');
    // A server-only namespace is allowed in a file without 'use client' (read on the server)
    const ok = (ns) => sent.has(ns) || (!isClient(source) && SERVER_ONLY.includes(ns));
    for (const ns of namespaces(source)) if (!ok(ns)) wrong.push(`${relative(ROOT, file)}: ${ns}`);
  }
  assert.deepEqual(wrong, []);
});
