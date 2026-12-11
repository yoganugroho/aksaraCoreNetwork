/**
 * A journal's APC prices and how to pay them (show-only: shown on the
 * public journal page, no payment is taken). No runtime imports, so
 * tests/apc.test.mjs can load this file directly.
 */

export interface BankAccount {
  label: string | null;
  bank_name: string;
  account_holder: string;
  account_number: string;
  currency: string;
  swift_bic: string | null;
}

/** GET /journals/{id}/apc-settings, and `apc` on the public journal. */
export interface ApcSettings {
  local_amount: number | null;
  local_currency: string | null;
  intl_amount: number | null;
  intl_currency: string;
  bank_accounts: BankAccount[];
  paypal: string | null;
  note: string | null;
}

export const MAX_BANK_ACCOUNTS = 2;

/** What the settings form edits: every input is a string. */
export interface ApcDraft {
  local_amount: string;
  local_currency: string;
  intl_amount: string;
  intl_currency: string;
  bank_accounts: { [K in keyof BankAccount]: string }[];
  paypal: string;
  note: string;
}

export const EMPTY_ACCOUNT = {
  label: '',
  bank_name: '',
  account_holder: '',
  account_number: '',
  currency: '',
  swift_bic: '',
};

const SWIFT = /^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$/;

export function normalizeCode(v: string): string {
  return v.replace(/\s+/g, '').toUpperCase();
}

/** ISO 9362: bank (4 letters), country (2), location (2), optional branch (3). */
export function isValidSwift(v: string): boolean {
  return SWIFT.test(normalizeCode(v));
}

export function toDraft(s: ApcSettings): ApcDraft {
  const text = (v: string | number | null) => (v === null ? '' : String(v));
  return {
    local_amount: text(s.local_amount),
    local_currency: text(s.local_currency),
    intl_amount: text(s.intl_amount),
    intl_currency: s.intl_currency,
    bank_accounts: s.bank_accounts.map((a) => ({
      label: text(a.label),
      bank_name: a.bank_name,
      account_holder: a.account_holder,
      account_number: a.account_number,
      currency: a.currency,
      swift_bic: text(a.swift_bic),
    })),
    paypal: text(s.paypal),
    note: text(s.note),
  };
}

/** The PUT body: blanks become null, codes upper case. */
export function toUpdate(d: ApcDraft): ApcSettings {
  const blank = (v: string) => (v.trim() === '' ? null : v.trim());
  const amount = (v: string) => (v.trim() === '' ? null : Number(v));
  const code = (v: string) => (v.trim() === '' ? null : normalizeCode(v));
  return {
    local_amount: amount(d.local_amount),
    local_currency: code(d.local_currency),
    intl_amount: amount(d.intl_amount),
    intl_currency: code(d.intl_currency) ?? 'USD',
    bank_accounts: d.bank_accounts.map((a) => ({
      label: blank(a.label),
      bank_name: a.bank_name.trim(),
      account_holder: a.account_holder.trim(),
      account_number: a.account_number.trim(),
      currency: normalizeCode(a.currency),
      swift_bic: code(a.swift_bic),
    })),
    paypal: blank(d.paypal),
    note: blank(d.note),
  };
}

/**
 * Field messages from a 422, keyed like "intl_amount" or
 * "bank_accounts.1.swift_bic": FastAPI's validation list, or the API's
 * own problem body ({errors: [{field, message}]}).
 */
export function apcFieldErrors(err: unknown): Record<string, string> {
  const detail = (err as { response?: { status?: number; data?: { detail?: unknown } } })?.response?.data?.detail;
  const out: Record<string, string> = {};
  if (Array.isArray(detail)) {
    for (const e of detail as { loc?: (string | number)[]; msg?: string }[]) {
      const path = (e.loc ?? []).filter((p) => p !== 'body').join('.');
      if (path && e.msg && !out[path]) out[path] = e.msg.replace(/^Value error, /, '');
    }
  } else if (detail && typeof detail === 'object') {
    for (const e of (detail as { errors?: { field: string; message: string }[] }).errors ?? []) {
      out[e.field] = e.message;
    }
  }
  return out;
}

/** A PayPal value is an email or a link; only a link gets an href. */
export function paypalHref(v: string): string | null {
  return /^https:\/\//i.test(v) ? v : null;
}

/** ISO 4217 codes the browser knows, for the currency inputs' suggestions. */
export function currencyCodes(): string[] {
  const intl = Intl as unknown as { supportedValuesOf?: (key: string) => string[] };
  return intl.supportedValuesOf?.('currency') ?? ['USD', 'EUR', 'GBP', 'IDR', 'MYR', 'SGD', 'JPY', 'AUD'];
}
