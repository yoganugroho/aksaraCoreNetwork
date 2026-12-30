import type { PublicJournal } from '@/lib/api';

/** A language's name in the page's language ("Indonesian", "Bahasa Indonesia"). */
export function languageName(tag: string, locale: string): string {
  try {
    return new Intl.DisplayNames([locale], { type: 'language' }).of(tag) ?? tag;
  } catch {
    return tag;
  }
}

/** Text cut to `max` characters, for meta tags. */
export function clip(text: string, max = 160): string {
  return text.length > max ? `${text.slice(0, max - 3).trimEnd()}...` : text;
}

export type TextBlock =
  | { kind: 'text'; text: string }
  | { kind: 'bullets' | 'numbers'; items: { text: string; number?: number }[] };

/** Plain text split into paragraphs and lists: a line starting with "- "
 * (also –, • or *) is a bullet, one starting with "1. " or "1) " is numbered. */
export function textBlocks(body: string): TextBlock[] {
  const blocks: TextBlock[] = [];
  for (const line of body.split(/\r?\n/)) {
    const [, number, text] = /^\s*(?:[-–•*]|(\d{1,2})[.)])\s+(\S.*)$/.exec(line) ?? [];
    const last = blocks.at(-1);
    if (text) {
      const kind = number ? 'numbers' : 'bullets';
      const item = number ? { text, number: Number(number) } : { text };
      if (last?.kind === kind) last.items.push(item);
      else blocks.push({ kind, items: [item] });
    } else if (last?.kind === 'text') last.text += `\n${line}`;
    else if (line.trim()) blocks.push({ kind: 'text', text: line });
  }
  return blocks.map((b) => (b.kind === 'text' ? { ...b, text: b.text.trimEnd() } : b));
}

/** Short description for the hero and for meta tags; `fallback` when the
 * journal has written none (site.summaryFallback). */
export function summary(j: PublicJournal, fallback: string, max = 160): string {
  return clip(j.description || j.scope || fallback, max);
}

/** The journal's ISSNs, print first; the component words each (site.issnKind). */
export function issns(j: PublicJournal): { issn: string; kind: 'print' | 'online' }[] {
  return [
    j.issn_print && { issn: j.issn_print, kind: 'print' as const },
    j.issn_online && { issn: j.issn_online, kind: 'online' as const },
  ].filter((x): x is { issn: string; kind: 'print' | 'online' } => Boolean(x));
}

export function languages(j: PublicJournal, locale: string): string[] {
  return [j.primary_language, ...j.other_languages]
    .filter((t): t is string => Boolean(t))
    .map((t) => languageName(t, locale));
}

type Translate = (key: string, values?: Record<string, string | number>) => string;

// Each helper below gets a translator for the site namespace:
// i18n: t = site

/** "ISSN 1234-5678 (print) · 2345-6789 (online)", or '' without one. `t` is
 * a translator for the site namespace. */
export function issnLine(j: PublicJournal, t: Translate): string {
  const list = issns(j);
  if (list.length === 0) return '';
  return t('issn', { issns: list.map((x) => t('issnKind', x)).join(' · ') });
}

/** "Vol. 3, No. 2 (2021): Special issue", worded through `t` (the site
 * namespace). */
export function issueText(
  i: { volume: number | null; number: string | null; year: number; title?: string | null },
  t: Translate,
): string {
  const parts = [i.volume != null && t('issue.volume', { volume: i.volume }), i.number && t('issue.number', { number: i.number })]
    .filter(Boolean)
    .join(', ');
  const base = t('issue.label', { parts, year: i.year });
  return i.title ? t('issue.titled', { label: base, title: i.title }) : base;
}
