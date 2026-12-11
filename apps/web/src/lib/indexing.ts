/**
 * Indexing and distribution for journal staff (tasks/indexing X13, X14): the
 * API's shapes and the pure helpers the settings page and deposit badges use.
 */

/** GET /journals/{id}/indexing-settings. Secrets come back as `…_set` only. */
export interface IndexingSettings {
  doi_prefix: string | null;
  doi_suffix_pattern: string;
  crossref_depositor_name: string | null;
  crossref_depositor_email: string | null;
  crossref_username: string | null;
  crossref_password_set: boolean;
  doaj_api_key_set: boolean;
  crossref_auto_deposit: boolean;
  doaj_auto_deposit: boolean;
}

/** PUT body: only the fields sent change. A secret left out is kept; `null` clears it. */
export type IndexingSettingsUpdate = Partial<
  Omit<IndexingSettings, 'crossref_password_set' | 'doaj_api_key_set'> & {
    crossref_password: string | null;
    doaj_api_key: string | null;
  }
>;

/** What the manager wants done with a stored secret. */
export type SecretEdit = { kind: 'keep' } | { kind: 'replace'; value: string } | { kind: 'clear' };

export interface IndexingForm {
  doi_prefix: string;
  doi_suffix_pattern: string;
  crossref_depositor_name: string;
  crossref_depositor_email: string;
  crossref_username: string;
  crossref_auto_deposit: boolean;
  doaj_auto_deposit: boolean;
  crossref_password: SecretEdit;
  doaj_api_key: SecretEdit;
}

export function formFrom(s: IndexingSettings): IndexingForm {
  return {
    doi_prefix: s.doi_prefix ?? '',
    doi_suffix_pattern: s.doi_suffix_pattern,
    crossref_depositor_name: s.crossref_depositor_name ?? '',
    crossref_depositor_email: s.crossref_depositor_email ?? '',
    crossref_username: s.crossref_username ?? '',
    crossref_auto_deposit: s.crossref_auto_deposit,
    doaj_auto_deposit: s.doaj_auto_deposit,
    crossref_password: { kind: 'keep' },
    doaj_api_key: { kind: 'keep' },
  };
}

const blank = (v: string) => v.trim() || null;

function secret(edit: SecretEdit): string | null | undefined {
  if (edit.kind === 'clear') return null;
  if (edit.kind === 'replace' && edit.value) return edit.value;
  return undefined; // keep: leave the field out
}

/** The PUT body for a form. Untouched secrets are left out, so the stored ones stay. */
export function updateFrom(f: IndexingForm): IndexingSettingsUpdate {
  const body: IndexingSettingsUpdate = {
    doi_prefix: blank(f.doi_prefix),
    doi_suffix_pattern: f.doi_suffix_pattern.trim(),
    crossref_depositor_name: blank(f.crossref_depositor_name),
    crossref_depositor_email: blank(f.crossref_depositor_email),
    crossref_username: blank(f.crossref_username),
    crossref_auto_deposit: f.crossref_auto_deposit,
    doaj_auto_deposit: f.doaj_auto_deposit,
  };
  const password = secret(f.crossref_password);
  if (password !== undefined) body.crossref_password = password;
  const key = secret(f.doaj_api_key);
  if (key !== undefined) body.doaj_api_key = key;
  return body;
}

/** The journal's OAI-PMH address: one endpoint per instance, served by the API. */
export function oaiBaseUrl(apiUrl: string): string {
  return `${apiUrl.replace(/\/+$/, '')}/oai`;
}

/** The OAI set holding this journal's records. */
export function oaiSet(shortName: string): string {
  return `journal:${shortName}`;
}

// --- Deposits (X14) ---------------------------------------------------------

export type DepositTarget = 'CROSSREF' | 'DOAJ';
export type DepositStatus = 'PENDING' | 'SUBMITTED' | 'REGISTERED' | 'FAILED';

export const DEPOSIT_TARGETS: readonly DepositTarget[] = ['CROSSREF', 'DOAJ'];
export const TARGET_LABELS: Readonly<Record<DepositTarget, string>> = { CROSSREF: 'Crossref', DOAJ: 'DOAJ' };

/** GET /articles/{id}/deposits rows, newest first. */
export interface DepositAttempt {
  id: string;
  target: DepositTarget;
  status: DepositStatus;
  doi: string | null;
  messages: string[];
  response_log: string | null;
  created_at: string;
  submitted_at: string | null;
  finished_at: string | null;
}

export type BadgeState = 'NOT_SENT' | 'PENDING' | 'REGISTERED' | 'FAILED';

/** Each state's badge tone; its name is indexing.badge.<STATE> in messages/en.json. */
export const BADGE: Readonly<Record<BadgeState, { tone: string }>> = {
  NOT_SENT: { tone: 'badge-neutral' },
  PENDING: { tone: 'badge-info' },
  REGISTERED: { tone: 'badge-success' },
  FAILED: { tone: 'badge-danger' },
};

/** The newest attempt at `target`, if any. */
export function latestAttempt(attempts: readonly DepositAttempt[], target: DepositTarget): DepositAttempt | undefined {
  return attempts
    .filter((a) => a.target === target)
    .reduce<DepositAttempt | undefined>((best, a) => (!best || a.created_at > best.created_at ? a : best), undefined);
}

/** The badge for a target: its latest attempt's status (SUBMITTED reads as Pending). */
export function badgeState(latest: DepositAttempt | undefined): BadgeState {
  if (!latest) return 'NOT_SENT';
  if (latest.status === 'PENDING' || latest.status === 'SUBMITTED') return 'PENDING';
  return latest.status;
}

/** A retry is offered once nothing is in flight. */
export function canRetry(latest: DepositAttempt | undefined): boolean {
  return badgeState(latest) !== 'PENDING';
}
