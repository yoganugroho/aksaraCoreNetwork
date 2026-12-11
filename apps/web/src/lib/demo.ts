/**
 * Demo mode on a public demo instance (docs/design/demo-mode.md §6): the
 * shape of GET /auth/demo and pure helpers. No runtime imports, so
 * tests/demo.test.mjs loads this file directly; the calls are demoApi in
 * api.ts and getDemoStatus in server-api.ts.
 */

export type DemoRole = 'admin' | 'journal_manager' | 'user';

export interface DemoAccount {
  role: DemoRole;
  label: string;
  email: string;
  landing_path: string;
}

/** GET /auth/demo (apps/api/app/routers/demo.py); always answers. */
export interface DemoStatus {
  enabled: boolean;
  sample_journal_short_name: string | null;
  resets_daily: boolean;
  accounts: DemoAccount[];
}

/** What the web assumes whenever the status can't be read: no demo UI. */
export const DEMO_DISABLED: DemoStatus = {
  enabled: false,
  sample_journal_short_name: null,
  resets_daily: false,
  accounts: [],
};

/** The demo role the signed-in user is, or null for any other account. */
export function activeDemoRole(email: string | null | undefined, accounts: DemoAccount[]): DemoRole | null {
  if (!email) return null;
  const lower = email.toLowerCase();
  return accounts.find((a) => a.email.toLowerCase() === lower)?.role ?? null;
}
