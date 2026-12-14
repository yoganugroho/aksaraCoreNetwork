/**
 * Where the publisher portal links a journal: its own domain when it has
 * one, else its built-in page on the platform. Pure, so `node --test` can load it.
 */
export function journalHref(journal: { short_name: string; custom_domain: string | null }): string {
  if (journal.custom_domain) return `https://${journal.custom_domain}/`;
  return `/j/${encodeURIComponent(journal.short_name)}`;
}
