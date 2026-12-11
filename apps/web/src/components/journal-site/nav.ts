import type { PublicJournal } from '@/lib/api';

export interface NavItem {
  /** A key under site.nav in messages/en.json */
  label: string;
  href: string;
}

/** Address of a page under the journal's home ("/", "/j/eco" or a full URL). */
export function journalPath(homeHref: string, path: string): string {
  return `${homeHref.replace(/\/$/, '')}${path}`;
}

/**
 * The public site's menu: only sections that have content. Section links go
 * through the home page so they also work from the guidelines page.
 */
export function journalNav(j: PublicJournal, homeHref: string): NavItem[] {
  const section = (id: string) => `${homeHref}#${id}`;
  const items: (NavItem | false)[] = [
    Boolean(j.description) && { label: 'about', href: section('about') },
    Boolean(j.scope) && { label: 'scope', href: section('scope') },
    Boolean(j.author_guidelines) && { label: 'guidelines', href: section('guidelines') },
    Boolean(j.apc) && { label: 'apc', href: section('apc') },
    j.board.length > 0 && { label: 'board', href: section('board') },
    j.indexers.length > 0 && { label: 'indexing', href: section('indexing') },
    j.has_issues && { label: 'currentIssue', href: section('current-issue') },
    // On the platform host, also for a journal on its own domain (platformHref in
    // ./links; not imported so node's test runner can load this file).
    j.has_issues && { label: 'archive', href: `${process.env.NEXT_PUBLIC_APP_URL ?? ''}/j/${j.short_name}/issues` },
  ];
  return items.filter((i): i is NavItem => Boolean(i));
}

/** The opening of the guidelines for the home page; `more` when there is more to read. */
export function guidelinesExcerpt(text: string, max = 400): { text: string; more: boolean } {
  const first = text.trim().split(/\n\s*\n/)[0];
  const cut = first.length > max ? `${first.slice(0, max - 3).trimEnd()}...` : first;
  return { text: cut, more: cut.length < text.trim().length };
}
