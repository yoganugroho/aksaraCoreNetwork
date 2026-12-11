/**
 * The journal submission wizard (SPEC-submissions R1–R7, task S10): types for
 * the draft API, the calls, and pure helpers (step order, which step a failed
 * check belongs to, ORCID and ROR format checks). The server checks
 * everything again; these only make the form helpful. No runtime imports,
 * so tests/submissions.test.mjs loads this file directly; the calls are in
 * submissions-api.ts.
 */

// ── Types (apps/api/app/schemas/submission_drafts.py) ─────────────────────

export type BlindModeName = 'SINGLE_BLIND' | 'DOUBLE_BLIND';
export type Component = 'MANUSCRIPT' | 'BLINDED_MANUSCRIPT' | 'TITLE_PAGE' | 'RESPONSE_TO_REVIEWERS';

export interface DraftJournal {
  id: string;
  name: string;
  short_name: string;
  primary_language: string | null;
  other_languages: string[];
  blind_mode: BlindModeName;
  license: { id: string; name: string; url: string } | null;
  allow_suggested_reviewers: boolean;
  require_coauthor_confirmation: boolean;
  author_disclosure_required: boolean;
  author_consent_required: boolean;
  extraction_allowed: boolean;
  /** "Translate with AI" is offered (PB8); the server still checks every run. */
  translation_allowed: boolean;
  ai_policy: string[];
}

export interface DraftText {
  language: string;
  title: string | null;
  abstract: string | null;
  keywords: string[] | null;
  /** Machine-translated until approved (submissions M2 delta 1); read-only. */
  machine_translated?: boolean;
  approved_at?: string | null;
}

export interface Affiliation {
  name: string;
  ror_id: string | null;
}

export interface Contributor {
  id: string;
  position: number;
  given_name: string | null;
  family_name: string | null;
  display_name: string;
  email: string | null;
  orcid_id: string | null;
  orcid_verified: boolean;
  credit_roles: string[];
  is_corresponding: boolean;
  confirmation: 'PENDING' | 'CONFIRMED' | 'DECLINED' | null;
  linked: boolean;
  affiliations: Affiliation[];
}

/** What PUT /contributors takes. `orcid_ref`: no request may be called orcid_id. */
export interface ContributorInput {
  given_name: string | null;
  family_name: string | null;
  display_name: string;
  email: string | null;
  orcid_ref: string | null;
  credit_roles: string[];
  is_corresponding: boolean;
  affiliations: Affiliation[];
}

export interface DraftFile {
  id: string;
  stage: 'SUBMISSION' | 'SUPPLEMENT';
  component: Component | null;
  original_filename: string;
  media_type: string | null;
  size_bytes: number | null;
}

export interface ReviewerSuggestion {
  kind: 'SUGGESTED' | 'EXCLUDED';
  name: string;
  email: string | null;
  reason: string | null;
}

export interface Declarations {
  ai_use?: { used: boolean; description?: string };
  conflicts?: { none: boolean; text?: string };
  funding?: { funder: string; grant: string }[];
  ethics?: string;
}

export interface Draft {
  id: string;
  journal_id: string;
  journal: DraftJournal;
  editorial_state: string;
  version_number: number;
  texts: DraftText[];
  reference_list: string[];
  cover_letter: string | null;
  contributors: Contributor[];
  declarations: Declarations;
  ai_consent_at: string | null;
  reviewer_suggestions: ReviewerSuggestion[];
  files: DraftFile[];
  waiting_for_coauthors: boolean;
}

export interface SubmitResult {
  number: number | null;
  display_number: string | null;
  editorial_state: string;
  waiting_for_coauthors: boolean;
}

export interface Suggestions {
  run_id: string;
  disposition: string;
  title: string | null;
  abstract: string | null;
  keywords: string[];
  contributors: {
    display_name: string;
    given_name: string | null;
    family_name: string | null;
    email: string | null;
    orcid_id: string | null;
    affiliations: string[];
    is_corresponding: boolean;
  }[];
  references: string[];
}

export type Choice = { action: 'accept' | 'edit' | 'discard'; value?: unknown } | null;

export interface CheckError {
  check?: string;
  field: string;
  message: string;
}

// ── Steps ─────────────────────────────────────────────────────────────────

export type Step = 'start' | 'files' | 'details' | 'authors' | 'declarations' | 'reviewers' | 'check';

// Step names are submissions.steps.<step> in messages/en.json

const ALL_STEPS: readonly Step[] = ['start', 'files', 'details', 'authors', 'declarations', 'reviewers', 'check'];

/** The steps this journal's wizard has: Reviewers only when it takes suggestions. */
export function stepsFor(journal: Pick<DraftJournal, 'allow_suggested_reviewers'>): Step[] {
  return ALL_STEPS.filter((s) => s !== 'reviewers' || journal.allow_suggested_reviewers);
}

/** A `?step=` value, or the first step when it isn't one of these. */
export function stepOf(param: string | null, steps: readonly Step[]): Step {
  return steps.includes(param as Step) ? (param as Step) : steps[0];
}

export function nextStep(step: Step, steps: readonly Step[]): Step | null {
  return steps[steps.indexOf(step) + 1] ?? null;
}

export function previousStep(step: Step, steps: readonly Step[]): Step | null {
  const i = steps.indexOf(step);
  return i > 0 ? steps[i - 1] : null;
}

// Submit check id (apps/api/app/submissions/catalog.py) -> the step that fixes it
const CHECK_STEP: Readonly<Record<string, Step>> = {
  'journal-open': 'start',
  consent: 'start',
  files: 'files',
  'response-to-reviewers': 'files',
  texts: 'details',
  contributors: 'authors',
  'corresponding-author': 'authors',
  declarations: 'declarations',
  license: 'check', // agreed next to the Submit button
};

/** Which step a failed check (from the submit 422) belongs to. */
export function stepForError(error: CheckError): Step {
  if (error.check && CHECK_STEP[error.check]) return CHECK_STEP[error.check];
  const head = error.field.split('.')[0];
  if (head === 'texts' || head === 'references' || head === 'cover_letter') return 'details';
  if (head === 'contributors') return 'authors';
  if (head === 'declarations') return 'declarations';
  if (head === 'license') return 'check';
  if (head === 'files') return 'files';
  if (head === 'reviewer_suggestions') return 'reviewers';
  return 'check';
}

/** The `errors` list of a problem response, or [] for anything else. */
export function problemErrors(err: unknown): CheckError[] {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    const errors = (detail as { errors?: unknown }).errors;
    if (Array.isArray(errors)) return errors as CheckError[];
  }
  return [];
}

/** The problem's `type` slug (e.g. "email-not-verified"), or null. */
export function problemType(err: unknown): string | null {
  const detail = (err as { response?: { data?: { detail?: { type?: unknown } } } })?.response?.data?.detail;
  const type = detail && typeof detail === 'object' ? detail.type : undefined;
  return typeof type === 'string' ? type.split('/').pop() ?? null : null;
}

// ── Files ─────────────────────────────────────────────────────────────────

// File kinds are submissions.components.<COMPONENT> in messages/en.json

/** The submission files the journal asks for (spec R2). */
export function requiredComponents(blindMode: BlindModeName): Component[] {
  return blindMode === 'DOUBLE_BLIND'
    ? ['MANUSCRIPT', 'BLINDED_MANUSCRIPT', 'TITLE_PAGE']
    : ['MANUSCRIPT'];
}

/** Components still missing from the draft, in the order they're asked for. */
export function missingComponents(blindMode: BlindModeName, files: Pick<DraftFile, 'component'>[]): Component[] {
  const have = new Set(files.map((f) => f.component));
  return requiredComponents(blindMode).filter((c) => !have.has(c));
}

// ── Identifiers ───────────────────────────────────────────────────────────

/** An ORCID iD with its check digit, bare or as an orcid.org link. */
export function orcidFormatOk(value: string): boolean {
  const id = value.trim().replace(/^https?:\/\/(www\.)?orcid\.org\//i, '').toUpperCase();
  if (!/^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$/.test(id)) return false;
  const digits = id.replace(/-/g, '');
  let total = 0;
  for (const d of digits.slice(0, -1)) total = (total + Number(d)) * 2;
  const check = (12 - (total % 11)) % 11;
  return digits.at(-1) === (check === 10 ? 'X' : String(check));
}

const CROCKFORD = '0123456789abcdefghjkmnpqrstvwxyz';

/** A ROR id with its checksum, bare or as a ror.org link. */
export function rorFormatOk(value: string): boolean {
  const id = value.trim().replace(/^https?:\/\/(www\.)?ror\.org\//i, '').toLowerCase();
  if (!/^0[0-9a-hjkmnp-tv-z]{6}[0-9]{2}$/.test(id)) return false;
  // 32^7 * 100 is about 3.4e12, well inside Number's exact integers
  let n = 0;
  for (const c of id.slice(0, 7)) n = n * 32 + CROCKFORD.indexOf(c);
  const check = 98 - ((n * 100) % 97);
  return id.slice(7) === String(check).padStart(2, '0');
}

/** A saved contributor as the PUT body expects it. */
export function toInput(c: Contributor): ContributorInput {
  return {
    given_name: c.given_name,
    family_name: c.family_name,
    display_name: c.display_name,
    email: c.email,
    orcid_ref: c.orcid_id,
    credit_roles: c.credit_roles,
    is_corresponding: c.is_corresponding,
    affiliations: c.affiliations,
  };
}

/** Move the item at `from` to `to`, returning a new list. */
export function moveItem<T>(items: readonly T[], from: number, to: number): T[] {
  if (to < 0 || to >= items.length) return [...items];
  const out = [...items];
  const [item] = out.splice(from, 1);
  out.splice(to, 0, item);
  return out;
}

// CRediT roles (apps/api/app/submissions/catalog.py)
/** The CRediT roles. `name` is what is stored on a contributor (the standard's
 * English name, which also goes into metadata); what a person reads is
 * submissions.credit.<id> in messages/en.json. */
export const CREDIT_ROLES: readonly { id: string; name: string }[] = [
  { id: 'conceptualization', name: 'Conceptualization' },
  { id: 'data-curation', name: 'Data curation' },
  { id: 'formal-analysis', name: 'Formal analysis' },
  { id: 'funding-acquisition', name: 'Funding acquisition' },
  { id: 'investigation', name: 'Investigation' },
  { id: 'methodology', name: 'Methodology' },
  { id: 'project-administration', name: 'Project administration' },
  { id: 'resources', name: 'Resources' },
  { id: 'software', name: 'Software' },
  { id: 'supervision', name: 'Supervision' },
  { id: 'validation', name: 'Validation' },
  { id: 'visualization', name: 'Visualization' },
  { id: 'writing-original-draft', name: 'Writing – original draft' },
  { id: 'writing-review-editing', name: 'Writing – review & editing' },
];

// ── Lists and states (task S11) ───────────────────────────────────────────

export interface SubmissionRow {
  id: string;
  journal_id: string;
  journal_name: string;
  number: number | null;
  display_number: string | null;
  editorial_state: string;
  version_number: number;
  title: string | null;
  submitted_at: string | null;
  updated_at: string;
}

export interface SubmissionPage {
  items: SubmissionRow[];
  total: number;
  page: number;
  page_size: number;
}

/** Every editorial state, in workflow order. */
export const STATES = [
  'DRAFT', 'SUBMITTED', 'DESK_REVIEW', 'DESK_REJECTED', 'RETURNED_TO_AUTHOR', 'UNDER_REVIEW',
  'AWAITING_DECISION', 'ACCEPTED', 'REJECTED', 'REVISION_REQUESTED', 'WITHDRAWN',
  'IN_COPYEDIT', 'IN_PRODUCTION', 'SCHEDULED', 'PUBLISHED',
] as const;

// State names are states.<STATE> in messages/en.json (useStateLabel in
// src/i18n/hooks.ts shows the state itself for one without a name).

const FINAL = new Set(['DESK_REJECTED', 'ACCEPTED', 'REJECTED', 'WITHDRAWN']);
const WITH_AUTHOR = new Set(['DRAFT', 'RETURNED_TO_AUTHOR', 'REVISION_REQUESTED']);

/** Badge tone: done, needs the author, or with the journal. */
export function stateTone(state: string): 'neutral' | 'warning' | 'info' | 'success' | 'danger' {
  if (state === 'ACCEPTED' || state === 'PUBLISHED') return 'success';
  if (state === 'WITHDRAWN' || state === 'DESK_REJECTED' || state === 'REJECTED') return 'neutral';
  if (WITH_AUTHOR.has(state)) return 'warning';
  return 'info';
}

// After acceptance the author can't withdraw (editorial-workflow M2 delta 3).
const AFTER_ACCEPTANCE = new Set(['IN_COPYEDIT', 'IN_PRODUCTION', 'SCHEDULED', 'PUBLISHED']);

/** The author may withdraw only before acceptance (spec R8, M2 delta 3). */
export function canWithdraw(state: string): boolean {
  return !FINAL.has(state) && !AFTER_ACCEPTANCE.has(state);
}

/** Where the author's row leads: the wizard while it's with them, else the read-only view. */
export function authorHref(row: Pick<SubmissionRow, 'id' | 'editorial_state'>): string {
  return WITH_AUTHOR.has(row.editorial_state)
    ? `/dashboard/submissions/${row.id}/edit`
    : `/dashboard/submissions/${row.id}`;
}

/** A relative app path to return to after signing in, or null (no open redirects). */
export function safeNext(value: string | null): string | null {
  if (!value || !value.startsWith('/') || value.startsWith('//') || value.includes('\\')) return null;
  return value;
}

// Detail views (apps/api/app/schemas/submissions.py)
export interface VersionContributor {
  position: number;
  display_name: string;
  orcid_id: string | null;
  orcid_verified: boolean;
  credit_roles: string[];
  is_corresponding: boolean;
  affiliations: Affiliation[];
  email?: string | null; // staff only
  linked?: boolean; // staff only
}

export interface SubmittedVersion {
  number: number;
  submitted_at: string;
  texts: DraftText[];
  contributors: VersionContributor[];
  references: string[];
  declarations: Declarations;
  response_to_reviewers: string | null;
  license: { id: string | null; url: string | null; agreed_at: string | null };
  cover_letter?: string | null; // staff only
}

export interface DetailFile {
  id: string;
  version_number: number;
  stage: string;
  component: Component | null;
  original_filename: string;
  filename: string;
}

export interface SubmissionDetail {
  id: string;
  journal_id: string;
  journal_name: string;
  number: number | null;
  display_number: string | null;
  editorial_state: string;
  version_number: number;
  versions: { number: number; submitted_at: string | null }[];
  withdrawn_at: string | null;
  updated_at: string;
  submitted: SubmittedVersion | null;
  files: DetailFile[];
  // staff only
  withdrawal_reason?: string | null;
  reviewer_suggestions?: ReviewerSuggestion[];
  contributor_changes?: { added: string[]; removed: string[]; order_changed: boolean } | null;
}

// ── ROR lookup (decision 3; API `GET /ror/organizations`) ──────────────────

export interface RorOrganization {
  id: string; // bare, e.g. 05dxps055
  name: string;
  country: string | null;
}

/** The text to look up, or null when it is too short to search (as on the server). */
export function rorQuery(text: string): string | null {
  const q = text.split(/\s+/).filter(Boolean).join(' ');
  return q.length >= 2 ? q : null;
}

/** How a lookup result is shown in the list. */
export function rorLabel(org: RorOrganization): string {
  return org.country ? `${org.name}, ${org.country}` : org.name;
}
