/**
 * The reviewer's side of peer review (SPEC-peer-review R2, R4, R5, AI; task
 * P9): the invitation, "My reviews", the portal, the review form and the
 * assistant panel. No runtime imports, so tests/reviewer.test.mjs loads it
 * directly; the API calls are in reviewer-api.ts.
 *
 * Anonymity (leak path 1): the pages render only what `invitationView` and
 * `paperView` pick from a response, field by field, so a field the API
 * might add later never reaches the screen without a change here.
 */

// ── Types (mirroring apps/api/app/peer_review/schemas_reviewer.py) ──────────

export interface Invitation {
  invited_name: string;
  invited_email: string;
  journal_name: string;
  title: string;
  abstract: string;
  review_days: number;
  editor_message: string | null;
}

export interface Accepted {
  alias: string;
  due_at: string;
}

export interface ReviewerFile {
  id: string;
  filename: string;
  size_bytes: number | null;
  media_type: string | null;
}

export interface ReviewDraft {
  recommendation: string | null;
  comments_to_author: string | null;
  confidential_comments: string | null;
  answers: Record<string, number>;
  submitted_at: string | null;
}

export interface AssignmentRow {
  id: string;
  alias: string;
  journal_name: string;
  title: string;
  status: string;
  due_at: string | null;
  round_open: boolean;
}

export interface Paper extends AssignmentRow {
  abstract: string;
  keywords: string[];
  review_guidelines: string | null;
  review_copy: ReviewerFile | null;
  attachments: ReviewerFile[];
  review: ReviewDraft | null;
  questions: { id: string; text: string; scale: number }[];
  recommendations: { id: string; name: string }[];
  assistant_offered: boolean;
}

export type CommentStatus = 'pending' | 'kept' | 'edited' | 'discarded';

export interface AssistantComment {
  id: string;
  agent: string | null;
  kind: string;
  section: string | null;
  content: string;
  evidence_quote: string | null;
  status: CommentStatus;
  edited_text: string | null;
}

export interface AssistantView {
  offered: boolean;
  status: 'PENDING' | 'RUNNING' | 'SUCCESS' | 'FAILED' | null;
  comments: AssistantComment[];
}

// ── The allowlists ──────────────────────────────────────────────────────────

type Loose = Record<string, unknown>;

const str = (v: unknown) => (typeof v === 'string' ? v : '');
const strOrNull = (v: unknown) => (typeof v === 'string' ? v : null);

function file(v: unknown): ReviewerFile | null {
  if (!v || typeof v !== 'object') return null;
  const f = v as Loose;
  return {
    id: str(f.id),
    filename: str(f.filename),
    size_bytes: typeof f.size_bytes === 'number' ? f.size_bytes : null,
    media_type: strOrNull(f.media_type),
  };
}

function draft(v: unknown): ReviewDraft | null {
  if (!v || typeof v !== 'object') return null;
  const d = v as Loose;
  const answers: Record<string, number> = {};
  for (const [k, n] of Object.entries((d.answers as Loose) ?? {})) if (typeof n === 'number') answers[k] = n;
  return {
    recommendation: strOrNull(d.recommendation),
    comments_to_author: strOrNull(d.comments_to_author),
    confidential_comments: strOrNull(d.confidential_comments),
    answers,
    submitted_at: strOrNull(d.submitted_at),
  };
}

/** The invitation as the page may show it: title, abstract, journal, the note. */
export function invitationView(data: unknown): Invitation {
  const d = (data ?? {}) as Loose;
  return {
    invited_name: str(d.invited_name),
    invited_email: str(d.invited_email),
    journal_name: str(d.journal_name),
    title: str(d.title),
    abstract: str(d.abstract),
    review_days: typeof d.review_days === 'number' ? d.review_days : 0,
    editor_message: strOrNull(d.editor_message),
  };
}

export function assignmentRow(data: unknown): AssignmentRow {
  const d = (data ?? {}) as Loose;
  return {
    id: str(d.id),
    alias: str(d.alias),
    journal_name: str(d.journal_name),
    title: str(d.title),
    status: str(d.status),
    due_at: strOrNull(d.due_at),
    round_open: d.round_open === true,
  };
}

/** The paper as the portal may show it (the reviewer schema, leak path 1). */
export function paperView(data: unknown): Paper {
  const d = (data ?? {}) as Loose;
  const list = (v: unknown) => (Array.isArray(v) ? v : []);
  return {
    ...assignmentRow(d),
    abstract: str(d.abstract),
    keywords: list(d.keywords).filter((k): k is string => typeof k === 'string'),
    review_guidelines: strOrNull(d.review_guidelines),
    review_copy: file(d.review_copy),
    attachments: list(d.attachments).map(file).filter((f): f is ReviewerFile => f !== null),
    review: draft(d.review),
    questions: list(d.questions).map((q: Loose) => ({ id: str(q.id), text: str(q.text), scale: typeof q.scale === 'number' ? q.scale : 5 })),
    recommendations: list(d.recommendations).map((r: Loose) => ({ id: str(r.id), name: str(r.name) })),
    assistant_offered: d.assistant_offered === true,
  };
}

// ── Assignments ─────────────────────────────────────────────────────────────

/** The reviewer's status as a key of reviews.status in messages/en.json
 * (`roundClosed`, or the API's status). */
export function reviewerStatus(row: Pick<AssignmentRow, 'status' | 'round_open'>): string {
  if (row.status === 'ACCEPTED' && !row.round_open) return 'roundClosed';
  return row.status;
}

/** Whole days until the due date, by calendar date: 0 today, negative when
 * overdue, null without one (reviews.due and reviews.overdue say it). */
export function dueDays(dueAt: string | null, now: Date = new Date()): number | null {
  if (!dueAt) return null;
  const day = (d: Date) => Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate());
  return Math.round((day(new Date(dueAt)) - day(now)) / 86_400_000);
}

/** Open work first (soonest due), then the rest. */
export function sortAssignments(rows: readonly AssignmentRow[]): AssignmentRow[] {
  const open = (r: AssignmentRow) => (r.status === 'ACCEPTED' && r.round_open ? 0 : 1);
  return [...rows].sort((a, b) => open(a) - open(b) || (a.due_at ?? '9').localeCompare(b.due_at ?? '9'));
}

// ── The form ────────────────────────────────────────────────────────────────

export type Form = Omit<ReviewDraft, 'submitted_at'>;

export const EMPTY_FORM: Form = { recommendation: null, comments_to_author: null, confidential_comments: null, answers: {} };

export function formOf(review: ReviewDraft | null): Form {
  if (!review) return { ...EMPTY_FORM, answers: {} };
  const { recommendation, comments_to_author, confidential_comments, answers } = review;
  return { recommendation, comments_to_author, confidential_comments, answers: { ...answers } };
}

/** Read-only once submitted, or when the round has closed (409 from the API). */
export function readOnly(paper: Pick<Paper, 'status' | 'round_open'>): boolean {
  return paper.status !== 'ACCEPTED' || !paper.round_open;
}

/** Only the fields that changed since the last save; null when nothing did. */
export function changes(saved: Form, current: Form): Partial<Form> | null {
  const out: Partial<Form> = {};
  if (saved.recommendation !== current.recommendation) out.recommendation = current.recommendation;
  if ((saved.comments_to_author ?? '') !== (current.comments_to_author ?? '')) out.comments_to_author = current.comments_to_author;
  if ((saved.confidential_comments ?? '') !== (current.confidential_comments ?? '')) out.confidential_comments = current.confidential_comments;
  if (JSON.stringify(sorted(saved.answers)) !== JSON.stringify(sorted(current.answers))) out.answers = current.answers;
  return Object.keys(out).length ? out : null;
}

function sorted(o: Record<string, number>) {
  return Object.fromEntries(Object.entries(o).sort(([a], [b]) => a.localeCompare(b)));
}

/** What is still missing before submitting, as keys of reviews.form.missing:
 * the API needs a recommendation. */
export function missingForSubmit(form: Form): string[] {
  const out: string[] = [];
  if (!form.recommendation) out.push('recommendation');
  return out;
}

// ── The assistant ───────────────────────────────────────────────────────────

// A comment's kind is reviews.assistant.kinds.<kind> in messages/en.json

/** Poll while the assistant is reading the paper. */
export function assistantBusy(view: Pick<AssistantView, 'status'> | null): boolean {
  return view?.status === 'PENDING' || view?.status === 'RUNNING';
}

/** Comments still waiting for a choice first, then the rest, in their order. */
export function pendingFirst(comments: readonly AssistantComment[]): AssistantComment[] {
  return [...comments].sort((a, b) => Number(a.status !== 'pending') - Number(b.status !== 'pending'));
}

/** Append a kept comment to the reviewer's own comments to the author. */
export function appendComment(existing: string | null, text: string): string {
  const head = (existing ?? '').trimEnd();
  return head ? `${head}\n\n${text.trim()}` : text.trim();
}
