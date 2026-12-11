// apiErrorMessage / isSuperAdmin from src/lib/api.ts. Run with: pnpm test
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { apiErrorMessage, isSuperAdmin } from '../src/lib/api.ts';

const axiosError = (status, detail) => ({ response: { status, data: { detail } } });

const FORBIDDEN = 'Only platform admins can do this.';

test('403 uses the caller-provided forbidden message', () => {
  const err = axiosError(403, { type: 'x', title: 'Forbidden', status: 403, detail: 'Required role: SUPER_ADMIN.' });
  assert.equal(apiErrorMessage(err, 'Failed.', FORBIDDEN), FORBIDDEN);
});

test('403 without a forbidden message falls back to the problem detail', () => {
  const err = axiosError(403, { title: 'Forbidden', detail: "You don't have permission to do this." });
  assert.equal(apiErrorMessage(err, 'Failed.'), "You don't have permission to do this.");
});

test('problem-detail objects are unwrapped instead of rendered raw', () => {
  const err = axiosError(409, { type: 'x', title: 'Conflict', status: 409, detail: 'Already exists.' });
  assert.equal(apiErrorMessage(err, 'Failed.'), 'Already exists.');
  assert.equal(apiErrorMessage(axiosError(404, { title: 'Not Found' }), 'Failed.'), 'Not Found');
});

test('string detail is returned as-is', () => {
  assert.equal(apiErrorMessage(axiosError(400, 'Bad name'), 'Failed.'), 'Bad name');
});

test('network errors and unexpected shapes use the fallback', () => {
  assert.equal(apiErrorMessage(new Error('Network Error'), 'Failed.'), 'Failed.');
  assert.equal(apiErrorMessage(undefined, 'Failed.'), 'Failed.');
  assert.equal(apiErrorMessage(axiosError(422, [{ msg: 'field required' }]), 'Failed.'), 'Failed.');
});

test('isSuperAdmin reads roles from /auth/me', () => {
  assert.equal(isSuperAdmin({ roles: ['SUPER_ADMIN'] }), true);
  assert.equal(isSuperAdmin({ roles: ['AUTHOR', 'REVIEWER'] }), false);
  assert.equal(isSuperAdmin({}), false); // API without roles yet
  assert.equal(isSuperAdmin(null), false);
});
