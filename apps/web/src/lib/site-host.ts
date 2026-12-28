/**
 * Which requests belong to a journal's own domain (SPEC-journal-setup R10).
 * Pure, so `node --test` can load it; src/proxy.ts applies the decision.
 */

export type HostDecision =
  | { kind: 'platform' }
  | { kind: 'journal-home'; rewrite: string } // the homepage or another public page
  | { kind: 'to-platform'; redirect: string };

const LOCAL = new Set(['localhost', '127.0.0.1', '[::1]']);

/** Public pages a journal's own domain serves, besides its homepage. */
const JOURNAL_PATHS = new Set(['/guidelines']);

/** Hostname of a Host / X-Forwarded-Host header, lowercased, without port. */
export function hostnameOf(header: string | null): string {
  const first = (header ?? '').split(',')[0].trim().toLowerCase();
  return first.startsWith('[') ? first.slice(0, first.indexOf(']') + 1) : first.split(':')[0];
}

/** What browser tabs call this install: the domain of its own address (NEXT_PUBLIC_APP_URL). */
export function siteName(appUrl: string | undefined): string {
  return appUrl && URL.canParse(appUrl) ? new URL(appUrl).hostname : 'Aksara Core Network';
}

/**
 * appUrl is the platform's own address (NEXT_PUBLIC_APP_URL). Without it the
 * platform host is unknown, so only *.localhost is treated as a journal host:
 * that keeps a misconfigured deployment working instead of rewriting everything.
 */
export function decide(host: string, pathname: string, appUrl: string | undefined): HostDecision {
  if (!host || LOCAL.has(host)) return { kind: 'platform' };
  let platform: URL | null = null;
  try {
    platform = appUrl ? new URL(appUrl) : null;
  } catch {
    platform = null;
  }
  if (platform ? host === platform.hostname : !host.endsWith('.localhost')) return { kind: 'platform' };

  if (pathname === '/') return { kind: 'journal-home', rewrite: `/sites/${encodeURIComponent(host)}` };
  const page = pathname.replace(/\/$/, '');
  if (JOURNAL_PATHS.has(page)) {
    return { kind: 'journal-home', rewrite: `/sites/${encodeURIComponent(host)}${page}` };
  }

  // Sign-in and the dashboard live on the platform host, where the cookie is.
  // Without a configured platform URL (development) there is nowhere safe to
  // send them: Next would turn a redirect to its own localhost origin into a
  // relative one and loop, so the page is served on the journal host instead.
  if (!platform) return { kind: 'platform' };
  return { kind: 'to-platform', redirect: `${platform.origin}${pathname}` };
}
