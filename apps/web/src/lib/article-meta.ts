/**
 * The scholarly tags of a public article page (SPEC-publishing R7; task PB7):
 * Highwire `citation_*` (what Google Scholar reads), Dublin Core, and
 * Schema.org `ScholarlyArticle` JSON-LD. Pure functions of the public API's
 * article, so they can be tested without rendering.
 *
 * Tags are returned as ordered [name, content] pairs, not an object, because
 * order matters: each `citation_author` is followed by that author's
 * `citation_author_institution` and `citation_author_orcid`.
 */

export interface PublicText {
  language: string;
  title: string | null;
  abstract: string | null;
  keywords: string[];
  machine_translated: boolean;
}

export interface PublicContributor {
  display_name: string;
  given_name: string | null;
  family_name: string | null;
  orcid: string | null;
  orcid_verified: boolean;
  is_corresponding: boolean;
  credit_roles: string[];
  affiliations: { name: string; ror: string | null }[];
}

export interface PublicIssue {
  id: string;
  volume: number | null;
  number: string | null;
  year: number;
  title: string | null;
  cover_date: string | null;
  published_at: string | null;
}

export interface PublicArticle {
  id: string;
  status: string;
  journal: {
    short_name: string;
    name: string;
    issn_print: string | null;
    issn_online: string | null;
    publisher: string | null;
  };
  issue: PublicIssue;
  texts: PublicText[];
  contributors: PublicContributor[];
  references: { raw: string; doi: string | null; structured: Record<string, unknown> | null }[];
  article_type: string | null;
  license_url: string | null;
  doi: string | null;
  doi_url: string | null;
  first_page: string | null;
  last_page: string | null;
  article_number: string | null;
  published_at: string | null;
  updated_at: string;
  url: string;
  pdf_url: string;
}

export type Tag = [name: string, content: string];

/** The text in the journal's primary language, else the first one. */
export function primaryText(a: Pick<PublicArticle, 'texts'>, primary: string | null): PublicText {
  return a.texts.find((t) => t.language === primary) ?? a.texts[0];
}

/** "Family, Given" when both are known; the name as shown otherwise. */
function authorName(c: PublicContributor): string {
  return c.family_name && c.given_name ? `${c.family_name}, ${c.given_name}` : c.display_name;
}

function issns(a: PublicArticle): string[] {
  return [a.journal.issn_print, a.journal.issn_online].filter((x): x is string => !!x);
}

function day(iso: string | null): string | null {
  return iso ? iso.slice(0, 10) : null;
}

/** Drops empty values, so no tag has blank content. */
function tags(pairs: [string, string | number | null | undefined][]): Tag[] {
  return pairs
    .filter(([, v]) => v !== null && v !== undefined && String(v).trim() !== '')
    .map(([n, v]) => [n, String(v)]);
}

export function citationTags(a: PublicArticle, primary: string | null): Tag[] {
  const text = primaryText(a, primary);
  const authors = a.contributors.flatMap((c): [string, string | null][] => [
    ['citation_author', authorName(c)],
    ...c.affiliations.map((x): [string, string] => ['citation_author_institution', x.name]),
    ['citation_author_orcid', c.orcid],
  ]);
  return tags([
    ['citation_title', text?.title],
    ...authors,
    ['citation_publication_date', day(a.published_at)?.replaceAll('-', '/')],
    ['citation_journal_title', a.journal.name],
    ...issns(a).map((x): [string, string] => ['citation_issn', x]),
    ['citation_publisher', a.journal.publisher],
    ['citation_volume', a.issue.volume],
    ['citation_issue', a.issue.number],
    // An article number (e-location id) goes where the first page would
    ['citation_firstpage', a.article_number ?? a.first_page],
    ['citation_lastpage', a.article_number ? null : a.last_page],
    ['citation_doi', a.doi],
    ['citation_pdf_url', a.pdf_url],
    ['citation_abstract_html_url', a.url],
    ['citation_language', text?.language],
    ['citation_keywords', text?.keywords.join('; ')],
  ]);
}

export function dublinCoreTags(a: PublicArticle, primary: string | null): Tag[] {
  const text = primaryText(a, primary);
  return tags([
    ['DC.title', text?.title],
    ...a.contributors.map((c): [string, string] => ['DC.creator', authorName(c)]),
    ['DC.date', day(a.published_at)],
    ['DC.identifier', a.doi_url ?? a.url],
    ['DC.publisher', a.journal.publisher],
    ['DC.source', a.journal.name],
    ['DC.language', text?.language],
    ['DC.rights', a.license_url],
    ['DC.type', 'Text'],
    ...(text?.keywords ?? []).map((k): [string, string] => ['DC.subject', k]),
  ]);
}

/** Drops null and undefined members, so the JSON-LD has no empty fields. */
function compact<T extends Record<string, unknown>>(o: T): Partial<T> {
  return Object.fromEntries(Object.entries(o).filter(([, v]) => v !== null && v !== undefined)) as Partial<T>;
}

export function jsonLd(a: PublicArticle, primary: string | null): Record<string, unknown> {
  const text = primaryText(a, primary);
  const list = issns(a);
  return compact({
    '@context': 'https://schema.org',
    '@type': 'ScholarlyArticle',
    headline: text?.title,
    name: text?.title,
    abstract: text?.abstract,
    inLanguage: text?.language,
    keywords: text?.keywords.length ? text.keywords.join(', ') : null,
    author: a.contributors.map((c) =>
      compact({
        '@type': 'Person',
        name: c.display_name,
        givenName: c.given_name,
        familyName: c.family_name,
        identifier: c.orcid,
        affiliation: c.affiliations.map((x) => compact({ '@type': 'Organization', name: x.name, sameAs: x.ror })),
      }),
    ),
    datePublished: day(a.published_at),
    dateModified: day(a.updated_at),
    url: a.url,
    sameAs: a.doi_url,
    identifier: a.doi_url,
    license: a.license_url,
    pageStart: a.article_number ? null : a.first_page,
    pageEnd: a.article_number ? null : a.last_page,
    pagination: a.article_number,
    isPartOf: compact({
      '@type': 'PublicationIssue',
      issueNumber: a.issue.number,
      datePublished: day(a.issue.published_at),
      isPartOf: compact({
        '@type': 'PublicationVolume',
        volumeNumber: a.issue.volume != null ? String(a.issue.volume) : null,
        isPartOf: compact({
          '@type': 'Periodical',
          name: a.journal.name,
          issn: list.length ? list : null,
          publisher: a.journal.publisher ? { '@type': 'Organization', name: a.journal.publisher } : null,
        }),
      }),
    }),
    encoding: { '@type': 'MediaObject', contentUrl: a.pdf_url, encodingFormat: 'application/pdf' },
  });
}

/** JSON for a `<script type="application/ld+json">`: `<` escaped, as the Next.js JSON-LD guide advises. */
export function safeJsonLd(value: unknown): string {
  return JSON.stringify(value).replace(/</g, '\\u003c');
}
