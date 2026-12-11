/**
 * Issues and articles for staff (SPEC-publishing R1–R5; task PB6): the API's
 * shapes and the pure helpers the pages use.
 */

export interface Issue {
  id: string;
  journal_id: string;
  volume: number | null;
  number: string | null;
  year: number;
  title: string | null;
  cover_date: string | null;
  status: 'DRAFT' | 'PUBLISHED';
  published_at: string | null;
}

export type ArticleStatus = 'SCHEDULED' | 'PUBLISHED' | 'WITHDRAWN';

export interface IssueArticleRow {
  id: string;
  title: string | null;
  source: 'EDITORIAL' | 'MANUAL' | 'OJS_IMPORT' | 'SHEET_IMPORT';
  status: ArticleStatus;
  position: number;
  manuscript_id: string | null;
  has_galley: boolean;
}

/** Imported articles were published elsewhere; their PDF is added afterwards. */
export function isImported(source: IssueArticleRow['source']): boolean {
  return source === 'OJS_IMPORT' || source === 'SHEET_IMPORT';
}

/** The key under publishing.source for an article's origin. */
export function sourceKey(source: IssueArticleRow['source']): 'EDITORIAL' | 'MANUAL' | 'IMPORTED' {
  return isImported(source) ? 'IMPORTED' : source === 'EDITORIAL' ? 'EDITORIAL' : 'MANUAL';
}

export interface IssueDetail extends Issue {
  articles: IssueArticleRow[];
}

export interface PublishCheck {
  ready: boolean;
  articles: { article_id: string; missing: string[] }[];
}

export interface TextRow {
  language: string;
  title: string | null;
  abstract: string | null;
  keywords: string[];
}

export interface Affiliation {
  name: string;
  ror_id: string | null;
}

export interface StaffContributor {
  given_name: string | null;
  family_name: string | null;
  display_name: string;
  orcid_id: string | null;
  orcid_verified: boolean;
  credit_roles: string[];
  is_corresponding: boolean;
  affiliations: Affiliation[];
}

/** What the edit and hand-entry routes take: a typed iD is `orcid_ref` (SPEC-identity R4). */
export interface ContributorInput {
  given_name: string | null;
  family_name: string | null;
  display_name: string;
  orcid_ref: string | null;
  credit_roles: string[];
  is_corresponding: boolean;
  affiliations: Affiliation[];
}

export interface Article {
  id: string;
  journal_id: string;
  issue_id: string;
  manuscript_id: string | null;
  source: IssueArticleRow['source'];
  status: ArticleStatus;
  position: number;
  article_type: string | null;
  license_url: string | null;
  doi: string | null;
  first_page: string | null;
  last_page: string | null;
  article_number: string | null;
  published_at: string | null;
  withdrawn_at: string | null;
  withdrawn_reason: string | null;
}

export interface ArticleDetail extends Article {
  texts: (TextRow & { machine_translated: boolean; approved_at: string | null })[];
  contributors: StaffContributor[];
  references: string[];
  galleys: { file_id: string; original_filename: string }[];
  doi_registered: boolean;
}

export interface ArticleFields {
  texts: TextRow[];
  contributors: ContributorInput[];
  references: string[];
  license_url: string | null;
  article_type: string | null;
  first_page: string | null;
  last_page: string | null;
  article_number: string | null;
}

/** A translator for publishing (next-intl's, or createTranslator's in tests). */
export type PublishingT = (key: string, values?: Record<string, string | number>) => string;

/** "Vol. 3, No. 2 (2026)", with the title after a colon (publishing.issue.*). */
export function issueLabel(i: Pick<Issue, 'volume' | 'number' | 'year'> & { title?: string | null }, t: PublishingT): string {
  // i18n: t = publishing
  const parts = [i.volume != null && t('issue.volume', { volume: i.volume }), i.number && t('issue.number', { number: i.number })]
    .filter(Boolean)
    .join(', ');
  const base = t('issue.label', { parts, year: i.year });
  return i.title ? t('issue.titled', { label: base, title: i.title }) : base;
}

// An article's status is publishing.articleStatus.<STATUS>.

/** The API's publish check (publishing.catalog.PUBLISH_CHECK), in its order; each is publishing.check.<id>. */
export const CHECK_ITEMS: readonly string[] = ['title', 'contributor', 'license', 'galley', 'issue', 'translation_approved'];

/** The list with the item at `index` moved by `delta`, kept within the ends. */
export function move<T>(list: readonly T[], index: number, delta: number): T[] {
  const to = index + delta;
  if (to < 0 || to >= list.length) return [...list];
  const next = [...list];
  const [item] = next.splice(index, 1);
  next.splice(to, 0, item);
  return next;
}

/** Signed-off papers in the production queue (production R5's `publishing` turn). */
export function readyToSchedule<T extends { turn: string | null; editorial_state: string }>(rows: T[]): T[] {
  return rows.filter((r) => r.turn === 'publishing' && r.editorial_state === 'IN_PRODUCTION');
}

/** The staff detail's contributors as the edit route takes them. */
export function editableContributors(rows: StaffContributor[]): ContributorInput[] {
  return rows.map((c) => ({
    given_name: c.given_name,
    family_name: c.family_name,
    display_name: c.display_name,
    orcid_ref: c.orcid_id,
    credit_roles: [...c.credit_roles],
    is_corresponding: c.is_corresponding,
    affiliations: c.affiliations.map((a) => ({ name: a.name, ror_id: a.ror_id })),
  }));
}

/** Pages or an article number (e-location id), not both (decided 2026-11-18); publishing.form.pagesOrNumber says so. */
export function pagesConflict(f: { first_page: string; last_page: string; article_number: string }): boolean {
  return Boolean(f.article_number.trim() && (f.first_page.trim() || f.last_page.trim()));
}

export type TranslationState = 'human' | 'needs-approval' | 'approved';

/** How a text was written (decision 9): typed by a person, or machine-translated and approved or not yet. */
export function translationState(t: { machine_translated?: boolean; approved_at?: string | null } | null | undefined): TranslationState {
  if (!t?.machine_translated) return 'human';
  return t.approved_at ? 'approved' : 'needs-approval';
}

// The labels are translation.needsApproval and translation.approved in
// messages/en.json; a text a person wrote has none.

/** A reference split into fields by the AI (PB9); the editor accepts or discards it. */
export interface ReferenceDraft {
  position: number;
  structured: {
    authors: string[];
    title: string | null;
    container: string | null;
    year: string | null;
    volume: string | null;
    issue: string | null;
    pages: string | null;
  };
  doi: string | null;
}

/** One line for a draft, for the editor to compare with the reference as written. */
export function draftLine(d: ReferenceDraft): string {
  const s = d.structured;
  const where = [s.container, s.volume && (s.issue ? `${s.volume}(${s.issue})` : s.volume), s.pages].filter(Boolean).join(', ');
  return [s.authors.join('; '), s.year && `(${s.year})`, s.title, where, d.doi && `doi:${d.doi}`].filter(Boolean).join(' · ');
}
