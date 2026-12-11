/**
 * Live indexing badges (SCImago SJR widget, openJR badge...). A manager
 * pastes the provider's embed snippet; only its link and image URL are kept,
 * never the HTML. The image is hotlinked, so it must come from an allowed
 * host (also allowed in the CSP img-src). Keep BADGE_HOSTS in sync with
 * BADGE_HOSTS in apps/api/app/journal_setup/site.py.
 *
 * Kept free of Next/React imports so `node --test` can load it directly.
 */

export const BADGE_HOSTS: readonly string[] = ['www.scimagojr.com', 'scimagojr.com', 'openjr.org'];

export function isBadgeUrl(url: string): boolean {
  try {
    const u = new URL(url);
    return u.protocol === 'https:' && BADGE_HOSTS.includes(u.hostname);
  } catch {
    return false;
  }
}

export type BadgeEmbed = { badgeUrl: string; link: string | null } | { error: 'notFound' | 'host' };

function attr(html: string, name: string): string | null {
  const m = html.match(new RegExp(`(?:^|\\s)${name}\\s*=\\s*(?:"([^"]*)"|'([^']*)')`, 'i'));
  return m ? (m[1] ?? m[2]).replace(/&amp;/g, '&').trim() : null;
}

/** Reads `<a href="…"><img src="…"></a>`, or a bare image URL. */
export function parseBadgeEmbed(text: string): BadgeEmbed {
  const s = text.trim();
  const src = /^https?:\/\/\S+$/i.test(s) ? s : attr(s, 'src');
  if (!src) return { error: 'notFound' };
  if (!isBadgeUrl(src)) return { error: 'host' };
  const href = attr(s, 'href');
  return { badgeUrl: src, link: href && /^https?:\/\//i.test(href) ? href : null };
}
