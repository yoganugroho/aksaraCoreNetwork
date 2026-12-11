// APC prices and how to pay them (show-only): the settings form's helpers.
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  apcFieldErrors,
  isValidSwift,
  normalizeCode,
  paypalHref,
  toDraft,
  toUpdate,
} from '../src/lib/apc.ts';

test('SWIFT/BIC codes have 8 or 11 characters and are normalized', () => {
  for (const ok of ['BNINIDJA', 'BNINIDJAXXX', 'bnin idja', 'DEUTDEFF500']) assert.ok(isValidSwift(ok), ok);
  for (const bad of ['', 'BNIN', 'BNINIDJAXX', '1NINIDJA', 'BNINIDJA-XX']) assert.ok(!isValidSwift(bad), bad);
  assert.equal(normalizeCode(' bnin idja '), 'BNINIDJA');
});

test('the form round-trips settings, blanks become null and codes upper case', () => {
  const settings = {
    local_amount: 1500000,
    local_currency: 'IDR',
    intl_amount: null,
    intl_currency: 'USD',
    bank_accounts: [
      { label: null, bank_name: 'BNI', account_holder: 'Eco', account_number: '0123', currency: 'IDR', swift_bic: null },
    ],
    paypal: null,
    note: null,
  };
  const draft = toDraft(settings);
  assert.equal(draft.local_amount, '1500000');
  assert.equal(draft.bank_accounts[0].swift_bic, '');
  assert.deepEqual(toUpdate(draft), settings);

  draft.bank_accounts[0].swift_bic = 'bnin idja';
  draft.bank_accounts[0].currency = 'idr';
  draft.intl_currency = '';
  draft.paypal = '  ';
  const body = toUpdate(draft);
  assert.equal(body.bank_accounts[0].swift_bic, 'BNINIDJA');
  assert.equal(body.bank_accounts[0].currency, 'IDR');
  assert.equal(body.intl_currency, 'USD');
  assert.equal(body.paypal, null);
});

test('422 messages are keyed by field path', () => {
  const pydantic = {
    response: {
      status: 422,
      data: {
        detail: [
          { loc: ['body', 'bank_accounts', 1, 'swift_bic'], msg: 'Value error, A SWIFT/BIC code has 8 or 11 letters' },
          { loc: ['body', 'paypal'], msg: 'Value error, Use the email' },
        ],
      },
    },
  };
  assert.deepEqual(apcFieldErrors(pydantic), {
    'bank_accounts.1.swift_bic': 'A SWIFT/BIC code has 8 or 11 letters',
    paypal: 'Use the email',
  });
  const problem = { response: { status: 422, data: { detail: { errors: [{ field: 'local_currency', message: 'Choose' }] } } } };
  assert.deepEqual(apcFieldErrors(problem), { local_currency: 'Choose' });
  assert.deepEqual(apcFieldErrors(new Error('network')), {});
});

test('only a PayPal link is clickable', () => {
  assert.equal(paypalHref('https://paypal.me/eco'), 'https://paypal.me/eco');
  assert.equal(paypalHref('pay@example.org'), null);
});
