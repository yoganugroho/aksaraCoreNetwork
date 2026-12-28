// Journal custom domains in the proxy (SPEC-journal-setup R10).
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { decide, hostnameOf, siteName } from '../src/lib/site-host.ts';

const APP = 'https://journals.example.org';

test('reads the hostname from Host / X-Forwarded-Host', () => {
  assert.equal(hostnameOf('Journal.Example.org:443'), 'journal.example.org');
  assert.equal(hostnameOf('a.example.org, proxy.internal'), 'a.example.org');
  assert.equal(hostnameOf('[::1]:3000'), '[::1]');
  assert.equal(hostnameOf(null), '');
});

test("pages are titled with the platform's own domain", () => {
  assert.equal(siteName(APP), 'journals.example.org');
  for (const unset of [undefined, '', 'not a url']) assert.equal(siteName(unset), 'Aksara Core Network');
});

test('the platform host and localhost are left alone', () => {
  assert.deepEqual(decide('journals.example.org', '/dashboard', APP), { kind: 'platform' });
  assert.deepEqual(decide('localhost', '/', APP), { kind: 'platform' });
});

test('a journal domain serves its homepage at /', () => {
  assert.deepEqual(decide('jae.ac.id', '/', APP), {
    kind: 'journal-home',
    rewrite: '/sites/jae.ac.id',
  });
});

test('a journal domain also serves its author guidelines', () => {
  for (const path of ['/guidelines', '/guidelines/']) {
    assert.deepEqual(decide('jae.ac.id', path, APP), {
      kind: 'journal-home',
      rewrite: '/sites/jae.ac.id/guidelines',
    });
  }
});

test('other paths on a journal domain go to the platform', () => {
  assert.deepEqual(decide('jae.ac.id', '/guidelines/extra', APP), {
    kind: 'to-platform',
    redirect: 'https://journals.example.org/guidelines/extra',
  });
  assert.deepEqual(decide('jae.ac.id', '/login', APP), {
    kind: 'to-platform',
    redirect: 'https://journals.example.org/login',
  });
});

test('without NEXT_PUBLIC_APP_URL only *.localhost counts as a journal host', () => {
  assert.deepEqual(decide('journals.example.org', '/', undefined), { kind: 'platform' });
  assert.deepEqual(decide('eco.localhost', '/', undefined), {
    kind: 'journal-home',
    rewrite: '/sites/eco.localhost',
  });
  // Nowhere to redirect to without a platform URL: served where it is.
  assert.deepEqual(decide('eco.localhost', '/dashboard', undefined), { kind: 'platform' });
});
