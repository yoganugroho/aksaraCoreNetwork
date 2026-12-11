/**
 * OJS imports for the journal manager (tasks/ojs-import OI9): the API's
 * shapes and the pure helpers the Imports page uses.
 */

export type RunStatus = 'PARSING' | 'READY' | 'IMPORTING' | 'CHECKING' | 'DONE' | 'FAILED';
export type ArticleAction = 'import' | 'update' | 'unchanged' | 'changed_locally' | 'problem';
export type IssueAction = 'import' | 'existing' | 'problem';

export interface ReportEntry {
  kind: string;
  message: string;
}

export interface FilledValue {
  field: string;
  value: unknown;
  source: 'default' | 'article';
  by: string;
  at: string;
}

export interface ReportArticle {
  ojs_id: string;
  title: string | null;
  doi: string | null;
  published_at: string | null;
  ojs_url: string;
  action: ArticleAction;
  article_id?: string;
  changes?: string[];
  reason?: string;
  filled?: FilledValue[];
  problems: ReportEntry[];
  warnings: ReportEntry[];
}

export interface ReportIssue {
  ojs_id: string;
  volume: number | null;
  number: string | null;
  year: number | null;
  title?: string | null;
  action: IssueAction;
  problems?: ReportEntry[];
  warnings?: ReportEntry[];
  articles: ReportArticle[];
}

export interface RunSummary {
  issues?: Record<string, number>;
  articles?: Record<string, number>;
  problems?: number;
  check?: number;
  error?: string;
}

export interface Difference {
  field: string;
  expected: unknown;
  found: unknown;
}

export interface RunReport {
  format?: string;
  version?: string;
  ojs_base_url?: string | null;
  can_confirm?: boolean;
  summary?: RunSummary;
  not_imported?: Record<string, number>;
  issues?: ReportIssue[];
  missing?: { ojs_type: string; ojs_id: string }[];
  error?: string;
  result?: { issues: Record<string, number>; articles: Record<string, number>; skipped: { ojs_id: string; reason: string }[] };
  failure?: { ojs_type?: string | null; ojs_id?: string | null; stage?: string; error: string };
  check?: {
    checked: number;
    with_differences: number;
    differences: Record<string, Difference[]>;
    not_checked: { ojs_id: string; reason: string }[];
  };
  dois?: { note: string; articles: { ojs_id: string; doi: string; ojs_url: string }[] };
}

/** Stored fills (R8): each entry with who and when. */
export interface StoredFills {
  license_defaults?: { from_year: number; to_year: number; license_url: string; by: string; at: string }[];
  articles?: Record<
    string,
    {
      license_url?: { value: string; by: string; at: string };
      article_type?: { value: string; by: string; at: string };
      affiliations?: { author: number; from: string; into: string[]; by: string; at: string }[];
    }
  >;
}

/** GET /journals/{id}/imports/{run_id} */
export interface ImportRun {
  id: string;
  journal_id: string;
  status: RunStatus;
  ojs_version: string | null;
  report: RunReport;
  fills: StoredFills;
  created_by: string | null;
  confirmed_by: string | null;
  confirmed_at: string | null;
  created_at: string;
}

/** GET /journals/{id}/imports */
export interface ImportRunRow {
  id: string;
  status: RunStatus;
  ojs_version: string | null;
  summary: RunSummary;
  created_by: string | null;
  confirmed_at: string | null;
  created_at: string;
}

/** POST …/update-doi-links (indexing X16) */
export interface DoiLinksResult {
  queued: { ojs_id: string; doi: string; attempt_id: string }[];
  skipped: { ojs_id: string; doi: string; reason: string }[];
  other_prefix: { ojs_id: string; doi: string }[];
}

/** A translator for ojsImport (next-intl's, or createTranslator's in tests). */
export interface OjsImportT {
  (key: string, values?: Record<string, string | number>): string;
  has: (key: string) => boolean;
}

/** "3 sent to Crossref · 47 already updated · 1 with another prefix, not sent" */
export function doiLinksLine(r: DoiLinksResult, t: OjsImportT): string {
  // i18n: t = ojsImport
  const already = r.skipped.filter((s) => s.reason === 'already updated').length;
  const going = r.skipped.length - already;
  return [
    t('doiLinks.sent', { count: r.queued.length }),
    going && t('doiLinks.onTheirWay', { count: going }),
    already && t('doiLinks.already', { count: already }),
    r.other_prefix.length && t('doiLinks.otherPrefix', { count: r.other_prefix.length }),
  ]
    .filter(Boolean)
    .join(' · ');
}

/** PUT …/fills */
export interface FillsBody {
  license_defaults: { from_year: number; to_year: number; license_url: string }[];
  articles: Record<
    string,
    { license_url?: string; article_type?: string; affiliations?: { author: number; from: string; into: string[] }[] }
  >;
}

// ── Status ────────────────────────────────────────────────────────────────

// A run's status is ojsImport.status.<STATUS> in messages/en.json

/** The worker has the run: the page polls it. */
export function isWorking(status: RunStatus): boolean {
  return status === 'PARSING' || status === 'IMPORTING' || status === 'CHECKING';
}

export function canConfirm(run: Pick<ImportRun, 'status' | 'report'>): boolean {
  return run.status === 'READY' && run.report?.can_confirm === true;
}

/** Why a ready run can't be confirmed, or null when it can. */
export function confirmBlocker(run: Pick<ImportRun, 'status' | 'report'>, t: OjsImportT): string | null {
  // i18n: t = ojsImport
  if (run.status !== 'READY' || canConfirm(run)) return null;
  const n = run.report?.summary?.problems ?? 0;
  if (n > 0) return t('blocker.problems', { count: n });
  return t('blocker.nothing');
}

export function canEditFills(run: Pick<ImportRun, 'status'>): boolean {
  return run.status === 'READY';
}

// ── The report ────────────────────────────────────────────────────────────

const ORDER: ArticleAction[] = ['import', 'update', 'unchanged', 'changed_locally', 'problem'];

/** "47 to import · 1 to update · 2 unchanged" (ojsImport.actions.*) */
export function summaryLine(summary: RunSummary | undefined, t: OjsImportT): string {
  // i18n: t = ojsImport
  const counts = summary?.articles;
  if (!counts) return '';
  return ORDER.filter((k) => counts[k]).map((k) => t(`actions.${k}`, { count: counts[k] })).join(' · ');
}

/** "48 imported · 2 unchanged", from the import's result (ojsImport.results.*). */
export function resultLine(result: RunReport['result'], t: OjsImportT): string {
  // i18n: t = ojsImport
  const counts = result?.articles;
  if (!counts) return '';
  return ORDER.filter((k) => counts[k] && t.has(`results.${k}`))
    .map((k) => t(`results.${k}`, { count: counts[k] }))
    .join(' · ');
}

/** What was left out, with its name (ojsImport.notImported.<kind>), zeros dropped. */
export function notImportedRows(counts: Record<string, number> | undefined, t: OjsImportT) {
  // i18n: t = ojsImport
  return Object.entries(counts ?? {})
    .filter(([, n]) => n > 0)
    .map(([kind, count]) => ({ kind, label: t.has(`notImported.${kind}`) ? t(`notImported.${kind}`) : kind, count }));
}

/** "Vol. 1 No. 2 (2021)", or "Issue (2021)" without either (ojsImport.issue.*). */
export function issueLabel(i: Pick<ReportIssue, 'volume' | 'number' | 'year'>, t: OjsImportT): string {
  // i18n: t = ojsImport
  const parts = [i.volume != null && t('issue.volume', { volume: i.volume }), i.number && t('issue.number', { number: i.number })]
    .filter(Boolean);
  const label = parts.join(' ') || t('issue.noNumbers');
  return i.year ? t('issue.year', { label, year: i.year }) : label;
}

export type ArticleRow = ReportArticle & { issueLabel: string };

/** Every article of the report, with its issue's label. */
export function articleRows(report: RunReport | undefined, t: OjsImportT): ArticleRow[] {
  return (report?.issues ?? []).flatMap((i) => i.articles.map((a) => ({ ...a, issueLabel: issueLabel(i, t) })));
}

// ── Fills (R8) ────────────────────────────────────────────────────────────

export interface SplitForm {
  author: string;
  from: string;
  into: string; // one affiliation per line
}

export interface ArticleFillForm {
  ojs_id: string;
  license_url: string;
  article_type: string;
  splits: SplitForm[];
}

export interface FillsForm {
  defaults: { from_year: string; to_year: string; license_url: string }[];
  articles: ArticleFillForm[];
}

export function emptyFills(): FillsForm {
  return { defaults: [], articles: [] };
}

export function fillsFrom(stored: StoredFills | undefined): FillsForm {
  return {
    defaults: (stored?.license_defaults ?? []).map((d) => ({
      from_year: String(d.from_year),
      to_year: String(d.to_year),
      license_url: d.license_url,
    })),
    articles: Object.entries(stored?.articles ?? {}).map(([ojs_id, f]) => ({
      ojs_id,
      license_url: f.license_url?.value ?? '',
      article_type: f.article_type?.value ?? '',
      splits: (f.affiliations ?? []).map((s) => ({ author: String(s.author), from: s.from, into: s.into.join('\n') })),
    })),
  };
}

const trim = (v: string) => v.trim();

/** The PUT body: blank rows and fields left out. */
export function fillsBody(form: FillsForm): FillsBody {
  const articles: FillsBody['articles'] = {};
  for (const a of form.articles) {
    const id = trim(a.ojs_id);
    if (!id) continue;
    const entry: FillsBody['articles'][string] = {};
    if (trim(a.license_url)) entry.license_url = trim(a.license_url);
    if (trim(a.article_type)) entry.article_type = trim(a.article_type);
    const splits = a.splits
      .filter((s) => trim(s.author) && trim(s.from))
      .map((s) => ({ author: Number(trim(s.author)), from: trim(s.from), into: s.into.split('\n').map(trim).filter(Boolean) }));
    if (splits.length) entry.affiliations = splits;
    if (Object.keys(entry).length) articles[id] = entry;
  }
  return {
    license_defaults: form.defaults
      .filter((d) => trim(d.from_year) && trim(d.to_year) && trim(d.license_url))
      .map((d) => ({ from_year: Number(trim(d.from_year)), to_year: Number(trim(d.to_year)), license_url: trim(d.license_url) })),
    articles,
  };
}
