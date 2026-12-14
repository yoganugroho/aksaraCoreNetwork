/**
 * The reviewer pool's settings (tasks/pool-connector PC9, SPEC-pool-connector
 * R1): the API's shapes and the pure helpers the two settings cards use.
 * While `feature_reviewer_pool` is off every pool route is 404, so a 404
 * means "hide the card".
 */

/** GET/PUT /admin/pool/settings. */
export interface PoolSettings {
  arn_base_url: string | null;
}

/** GET/PUT /journals/{id}/pool. The key and secret never come back. */
export interface PoolConnection {
  connected: boolean;
  key_last4: string | null;
  last_success_at: string | null;
  connected_at: string | null;
}

/** POST /journals/{id}/pool/test: how ARN knows this journal. */
export interface PoolTest {
  ok: boolean;
  journal_name: string | null;
  journal_country: string | null;
}

type ErrorResponse = { response?: { status?: number; data?: { detail?: unknown } } };

/** A 404 from a pool route: the feature is off (or the route is absent). */
export function poolIsOff(err: unknown): boolean {
  return (err as ErrorResponse)?.response?.status === 404;
}

/** The connector's ARN errors come as `{code, message}`; other errors as usual. */
export function arnMessage(err: unknown): string | null {
  const detail = (err as ErrorResponse)?.response?.data?.detail;
  if (detail && typeof detail === 'object' && 'message' in detail) {
    const message = (detail as { message?: unknown }).message;
    if (typeof message === 'string' && message) return message;
  }
  return null;
}

// As the API checks them (ConnectBody): 12–200 characters, no spaces
const KEY = /^arnk_\S{7,195}$/;
const SECRET = /^whsec_\S{6,194}$/;

/** Which pasted value is wrong, before sending it: a message key under pool.journal, or null. */
export function credentialsProblem(key: string, secret: string): 'badKey' | 'badSecret' | null {
  if (!KEY.test(key.trim())) return 'badKey';
  if (!SECRET.test(secret.trim())) return 'badSecret';
  return null;
}

/** Where ARN sends this journal's events (pool-api.yaml): the install's API address. */
export function webhookUrl(apiUrl: string, journalId: string): string {
  return `${apiUrl.replace(/\/+$/, '')}/pool/webhooks/${journalId}`;
}

// ── The round's pool panel (PC10, SPEC-pool-connector R2–R5) ──────────────

export type PoolJobStatus =
  | 'OPEN'
  | 'AWAITING_FUNDING'
  | 'FUNDED'
  | 'AWAITING_ACCEPTANCE'
  | 'ACCEPTED'
  | 'EXPIRED'
  | 'CANCELLED'
  | 'DONE';

/**
 * GET …/rounds/{n}/pool-jobs. `pay_url` only for the journal manager and the EIC.
 * A free job (diamond OA) has no fee: it awaits the reviewer's acceptance, not funding.
 */
export interface PoolJob {
  id: string;
  round_id: string;
  field: string;
  keywords: string[];
  country: string;
  /** The manuscript's language (BCP 47); null on jobs posted before ARN contract 0.2.0. */
  language: string | null;
  free: boolean;
  fee_cents: number | null;
  deadline_days: number;
  status: PoolJobStatus;
  created_at: string;
  confirmed_name: string | null;
  confirmed_orcid: string | null;
  funding_deadline: string | null;
  acceptance_deadline: string | null;
  pay_url: string | null;
}

/** POST …/rounds/{n}/pool-jobs. */
export interface PoolJobIn {
  field: string;
  keywords: string[];
  language: string;
  free?: boolean;
  /** Absent on a free job. */
  fee_cents?: number;
  deadline_days: number;
}

/** GET /journals/{id}/pool/fields: ARN's fixed list. */
export interface PoolField {
  id: string;
  name: string;
  suggested_min_cents: number;
  suggested_max_cents: number;
}

export interface PoolFields {
  fields: PoolField[];
  floor_cents: number;
  /** ARN lets this journal post free jobs (it declared it charges no APC). */
  free_jobs_allowed: boolean;
  /** The journal's languages, primary first: the choices for the manuscript's language. */
  languages: string[];
}

/** A pool reviewer as ARN returns them. */
export interface PoolReviewer {
  reviewer_id: string;
  name: string;
  orcid: string;
  bio?: string;
  topics: string[];
  country: string;
  /** Languages they review in (BCP 47). Shown only; never a filter. */
  languages: string[];
  /** Available for free jobs. */
  free_jobs: boolean;
  rating?: number | null;
  past_jobs: number;
}

/** An applicant, with Core's screening: why they can't be confirmed, and warnings. */
export interface PoolApplicant extends PoolReviewer {
  blocked: string | null;
  warnings: string[];
}

export interface PoolSearch {
  reviewers: PoolReviewer[];
  next_cursor?: string | null;
}

export const POOL_BADGES: Readonly<Record<PoolJobStatus, string>> = {
  OPEN: 'badge-info',
  AWAITING_FUNDING: 'badge-warning',
  FUNDED: 'badge-success',
  AWAITING_ACCEPTANCE: 'badge-warning',
  ACCEPTED: 'badge-success',
  DONE: 'badge-neutral',
  EXPIRED: 'badge-danger',
  CANCELLED: 'badge-neutral',
};

/** "12.50" → 1250; null when it isn't an amount in dollars and cents. */
export function dollarsToCents(text: string): number | null {
  const m = /^\s*\$?\s*(\d{1,7})(?:\.(\d{1,2}))?\s*$/.exec(text);
  if (!m) return null;
  return Number(m[1]) * 100 + Number((m[2] ?? '0').padEnd(2, '0'));
}

/** The editor's keywords, typed with commas: trimmed, empty ones dropped, repeats (any case) once. */
export function parseKeywords(text: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of text.split(',')) {
    const k = raw.trim().replace(/\s+/g, ' ');
    if (!k || seen.has(k.toLowerCase())) continue;
    seen.add(k.toLowerCase());
    out.push(k);
  }
  return out;
}

export const MAX_KEYWORDS = 5;

// BCP 47, as ARN checks it (pool-api.yaml Language)
const LANGUAGE = /^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$/;

/** What's wrong with the job form, as a message key under pool.round, or null. A free job has no fee. */
export function jobProblem(
  form: { field: string; keywords: string; language: string; free: boolean; fee: string; days: string },
  floorCents: number,
): 'needField' | 'needKeywords' | 'tooManyKeywords' | 'badLanguage' | 'badFee' | 'feeBelowFloor' | 'badDays' | null {
  if (!form.field) return 'needField';
  const keywords = parseKeywords(form.keywords);
  if (keywords.length === 0) return 'needKeywords';
  if (keywords.length > MAX_KEYWORDS) return 'tooManyKeywords';
  if (!LANGUAGE.test(form.language.trim())) return 'badLanguage';
  if (!form.free) {
    const cents = dollarsToCents(form.fee);
    if (cents === null) return 'badFee';
    if (cents < floorCents) return 'feeBelowFloor';
  }
  const days = Number(form.days);
  if (!Number.isInteger(days) || days < 1 || days > 365) return 'badDays';
  return null;
}

export type PoolReviewAction = 'approve' | 'revision' | 'reject';

/**
 * The pool actions on a review (R5): a submitted pool review is approved or
 * gets its one revision; once that revision was asked for, the replacement is
 * approved or rejected. ARN refuses a repeat, and says so.
 */
export function poolReviewActions(a: {
  status: string;
  pool_job_id?: string | null;
  revision_reason?: string | null;
}): PoolReviewAction[] {
  if (!a.pool_job_id || a.status !== 'SUBMITTED') return [];
  return a.revision_reason ? ['approve', 'reject'] : ['approve', 'revision'];
}

/**
 * A funded job (or an accepted free one) whose reviewer has no invitation in this
 * round: the invitation failed (see the timeline).
 */
export function fundedButNotInvited(
  job: Pick<PoolJob, 'id' | 'status'>,
  assignments: readonly { pool_job_id?: string | null }[],
): boolean {
  return (job.status === 'FUNDED' || job.status === 'ACCEPTED') && !assignments.some((a) => a.pool_job_id === job.id);
}
