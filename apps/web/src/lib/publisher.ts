/**
 * Where the publisher portal links a journal: its own domain when it has
 * one, else its built-in page on the platform. Pure, so `node --test` can load it.
 */
export function journalHref(journal: { short_name: string; custom_domain: string | null }): string {
  if (journal.custom_domain) return `https://${journal.custom_domain}/`;
  return `/j/${encodeURIComponent(journal.short_name)}`;
}

/**
 * The publisher's website for the portal's footer; null when it is this
 * install's own front page, which the reader is already on. `appUrl` is
 * NEXT_PUBLIC_APP_URL.
 */
export function otherWebsite(website: string | null, appUrl: string | undefined): string | null {
  if (!website || !appUrl || !URL.canParse(website) || !URL.canParse(appUrl)) return website;
  const bare = (url: URL) => url.hostname.replace(/^www\./, '');
  const site = new URL(website);
  return site.pathname === '/' && bare(site) === bare(new URL(appUrl)) ? null : website;
}
