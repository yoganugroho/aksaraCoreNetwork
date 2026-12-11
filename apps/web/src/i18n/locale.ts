/**
 * Which interface language a request gets (tasks/web-i18n L2). No imports,
 * so tests load it directly.
 *
 * The URL has no language in it (public article addresses are what DOIs
 * point at), so `proxy.ts` tells the request config which journal a public
 * page belongs to, in a request header it always sets itself.
 */

/** English, bundled with the app; every pack is laid over it. */
export const DEFAULT_LOCALE = 'en';

/** The journal's short name, on /j/{short}/… pages. */
export const JOURNAL_HEADER = 'x-acn-journal';
/** The custom domain, on a journal's own site (rewritten to /sites/{host}). */
export const SITE_HOST_HEADER = 'x-acn-site-host';

export function journalShortOf(pathname: string): string | null {
  const m = /^\/j\/([^/]+)/.exec(pathname);
  if (!m) return null;
  try {
    return decodeURIComponent(m[1]);
  } catch {
    return null;
  }
}

/** The request headers to pass on: the browser's, without any journal
 * header of its own, plus the one this request gets. */
export function journalHeaders(
  incoming: Record<string, string>,
  pathname: string,
  siteHost: string | null,
): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(incoming)) {
    if (k.toLowerCase() !== JOURNAL_HEADER && k.toLowerCase() !== SITE_HOST_HEADER) out[k] = v;
  }
  if (siteHost) out[SITE_HOST_HEADER] = siteHost;
  else {
    const short = journalShortOf(pathname);
    if (short) out[JOURNAL_HEADER] = short;
  }
  return out;
}

/** `wanted` (a BCP 47 tag, e.g. the journal's primary language) when its pack,
 * or its base language's, is installed; English otherwise. */
export function chooseLocale(wanted: string | null | undefined, installed: (locale: string) => boolean): string {
  if (!wanted) return DEFAULT_LOCALE;
  for (const tag of [wanted, wanted.split('-')[0]]) {
    if (tag === DEFAULT_LOCALE) return DEFAULT_LOCALE;
    if (installed(tag)) return tag;
  }
  return DEFAULT_LOCALE;
}

// ── A person's own choice (L4) ─────────────────────────────────────────────
// Saved on the account (users.ui_language); the browser keeps a copy in a
// cookie so the server can pick the language without asking the API on every
// request. AuthContext brings the cookie back in step with the account.

export const UI_LANGUAGE_COOKIE = 'acn_ui_language';

export function uiLanguageCookie(locale: string | null): string {
  return `${UI_LANGUAGE_COOKIE}=${encodeURIComponent(locale ?? DEFAULT_LOCALE)}; Path=/; Max-Age=31536000; SameSite=Lax`;
}

/** The chosen locale from a `document.cookie` string, if any. */
export function cookieLocale(cookies: string): string | null {
  for (const part of cookies.split(';')) {
    const [name, ...rest] = part.trim().split('=');
    if (name === UI_LANGUAGE_COOKIE) return decodeURIComponent(rest.join('=')) || null;
  }
  return null;
}

/** Whether the cookie says something else than the account (none is English). */
export function cookieOutOfStep(cookie: string | null, account: string | null | undefined): boolean {
  return (cookie || DEFAULT_LOCALE) !== (account || DEFAULT_LOCALE);
}

// ── The viewer's time zone (L9) ────────────────────────────────────────────
// Dates are formatted in one time zone on the server and in the browser, so
// they hydrate the same: the browser's own zone, kept in a cookie by
// TimeZoneSync, and UTC until that cookie exists (a first visit).

export const TIME_ZONE_COOKIE = 'acn_time_zone';
export const DEFAULT_TIME_ZONE = 'UTC';

/** The time zone to format in: the cookie's, when it is a real IANA zone. */
export function chooseTimeZone(cookie: string | null | undefined): string {
  if (!cookie) return DEFAULT_TIME_ZONE;
  try {
    new Intl.DateTimeFormat('en', { timeZone: cookie });
    return cookie;
  } catch {
    return DEFAULT_TIME_ZONE;
  }
}

export function timeZoneCookie(timeZone: string): string {
  return `${TIME_ZONE_COOKIE}=${encodeURIComponent(timeZone)}; Path=/; Max-Age=31536000; SameSite=Lax`;
}

/** The time zone from a `document.cookie` string, if any. */
export function cookieTimeZone(cookies: string): string | null {
  for (const part of cookies.split(';')) {
    const [name, ...rest] = part.trim().split('=');
    if (name === TIME_ZONE_COOKIE) return decodeURIComponent(rest.join('=')) || null;
  }
  return null;
}
