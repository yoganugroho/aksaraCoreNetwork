/**
 * Notification helpers for the bell and the Settings test email
 * (SPEC-notifications R6). No runtime imports, so
 * tests/notifications.test.mjs can load this file directly.
 */
import type { EmailStatus, EmailStatusRead } from './api';

// Poll the unread count every 60 s, and not while the tab is hidden.
export const UNREAD_COUNT_POLL = {
  refetchInterval: 60_000,
  refetchIntervalInBackground: false,
} as const;

/**
 * The link_path to navigate to, or null if it isn't a plain relative app
 * path. The API refuses unsafe paths too; this is the second check, since
 * "//host" and "/\host" both send the browser to another site.
 */
export function safeLinkPath(path: string | null | undefined): string | null {
  if (!path || !path.startsWith('/') || path.startsWith('//')) return null;
  if (path.includes('\\') || /[\u0000-\u001f\u007f\s]/.test(path)) return null;
  return path;
}

export function badgeText(count: number | undefined): string {
  if (!count) return '';
  return count > 99 ? '99+' : String(count);
}


// Settings "Send test email": poll the delivery status until it's final,
// but give up after a minute (e.g. no worker running).
export const TEST_EMAIL_POLL = { intervalMs: 2_000, giveUpMs: 60_000 } as const;

export function isFinalEmailStatus(status: EmailStatus | undefined): boolean {
  return status === 'SENT' || status === 'SKIPPED' || status === 'FAILED';
}

export type ResultTone = 'ok' | 'warn' | 'error' | 'pending';

/** The test email's outcome, worded through `t` (the testEmail namespace). */
export function testEmailResult(
  result: Pick<EmailStatusRead, 'email_status' | 'email_last_error'>,
  gaveUp: boolean,
  t: (key: string, values?: Record<string, string>) => string,
): { tone: ResultTone; text: string } {
  // i18n: t = testEmail
  switch (result.email_status) {
    case 'SENT':
      return { tone: 'ok', text: t('sent') };
    case 'SKIPPED':
      return { tone: 'warn', text: t('skipped') };
    case 'FAILED':
      return { tone: 'error', text: t('failed', { error: result.email_last_error || t('unknownError') }) };
    default:
      return gaveUp ? { tone: 'warn', text: t('stuck') } : { tone: 'pending', text: t('sending') };
  }
}
