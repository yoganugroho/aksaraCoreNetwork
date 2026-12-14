/**
 * Peer review for editors (SPEC-peer-review R1–R3, R5; task P8): types and
 * pure helpers for rounds, invitations, the review copy and reviews. No
 * runtime imports, so tests/peer-review.test.mjs loads it directly; the API
 * calls are in peer-review-api.ts. The API stays the authority on every rule.
 */
import type { ReviewerSuggestion } from './submissions';

// ── Types (mirroring apps/api/app/schemas/peer_review.py) ───────────────────

export type BlindMode = 'SINGLE_BLIND' | 'DOUBLE_BLIND';
export type CopyStatus = 'PENDING' | 'CLEAN' | 'HITS' | 'NOT_SCANNED' | 'FAILED' | 'NOT_REQUIRED';

export interface Round {
  id: string;
  number: number;
  version_number: number;
  blind_mode: BlindMode;
  review_copy_file_id: string | null;
  review_copy_status: CopyStatus | null;
  releasable: boolean;
  started_at: string;
  closed_at: string | null;
  close_reason: string | null;
  reopened_at: string | null;
  invited: number;
  accepted: number;
  submitted: number;
}

export type AssignmentStatus = 'INVITED' | 'ACCEPTED' | 'DECLINED' | 'SUBMITTED' | 'CANCELLED' | 'EXPIRED';

export interface Assignment {
  id: string;
  invited_email: string;
  invited_name: string;
  status: AssignmentStatus;
  alias: string | null;
  invited_at: string;
  responded_at: string | null;
  due_at: string | null;
  editor_message: string | null;
  decline_reason: string | null;
  suggested_alternate: string | null;
  reminders_sent: number;
  /** A reviewer hired from the pool (pool-connector); absent when the API predates it */
  pool_job_id?: string | null;
  /** A free pool job (diamond OA): approving pays nothing. */
  pool_job_free?: boolean;
  /** Set once their one revision was asked for */
  revision_reason?: string | null;
}

export interface Invite {
  email: string;
  name: string;
  message?: string | null;
  confirm?: boolean;
}

export interface ReviewFile {
  id: string;
  original_filename: string;
  filename: string;
}

export interface Review {
  assignment_id: string;
  round_number: number;
  alias: string | null;
  reviewer_name: string;
  reviewer_email: string;
  status: AssignmentStatus;
  recommendation: string | null;
  comments_to_author: string | null;
  confidential_comments: string | null;
  answers: Record<string, number>;
  assistant_used: boolean;
  submitted_at: string | null;
  attachments: ReviewFile[];
}

/** The review copy as GET /manuscripts/{id}/files gives it to staff. */
export interface CopyFile {
  id: string;
  anon_status: CopyStatus | null;
  anon_report: { hits?: { page: number; kind: string; excerpt: string }[]; pages_without_text?: number[]; error?: string } | null;
  confirmed_at: string | null;
}

// ── Rounds ──────────────────────────────────────────────────────────────────

/** The round to show: the one asked for, else the latest. */
export function pickRound(rounds: readonly Round[], number?: number | null): Round | null {
  if (rounds.length === 0) return null;
  const latest = rounds.reduce((a, b) => (b.number > a.number ? b : a));
  return rounds.find((r) => r.number === number) ?? latest;
}

export function isOpen(round: Pick<Round, 'closed_at'>): boolean {
  return round.closed_at === null;
}

/** Only the latest round reopens, once closed (P2). */
export function canReopen(rounds: readonly Round[], round: Round): boolean {
  return !isOpen(round) && pickRound(rounds)?.id === round.id;
}

/** Closing with no submitted review needs a reason (R1). */
export function closeNeedsReason(round: Pick<Round, 'submitted'>): boolean {
  return round.submitted === 0;
}

// ── The review copy ─────────────────────────────────────────────────────────

export interface CopyState {
  /** The sentence for the editor: peerReview.copy.states.<key>. */
  key: 'singleBlind' | 'confirmed' | 'pending' | 'failed' | 'hits' | 'notScanned' | 'clean';
  /** The editor can release it now (double-blind, scanned, not yet confirmed). */
  confirmable: boolean;
  /** Confirming needs the editor to acknowledge the scan's warnings. */
  warnings: boolean;
  tone: 'ok' | 'wait' | 'warn' | 'danger';
}

/** What the editor sees about the round's review copy, and what they can do. */
export function copyState(round: Pick<Round, 'blind_mode' | 'review_copy_status' | 'releasable'>): CopyState {
  const s = round.review_copy_status;
  if (round.blind_mode === 'SINGLE_BLIND' || s === 'NOT_REQUIRED') {
    return { key: 'singleBlind', confirmable: false, warnings: false, tone: 'ok' };
  }
  if (round.releasable) {
    return { key: 'confirmed', confirmable: false, warnings: false, tone: 'ok' };
  }
  switch (s) {
    case 'PENDING':
      return { key: 'pending', confirmable: false, warnings: false, tone: 'wait' };
    case 'FAILED':
      return { key: 'failed', confirmable: false, warnings: false, tone: 'danger' };
    case 'HITS':
      return { key: 'hits', confirmable: true, warnings: true, tone: 'warn' };
    case 'NOT_SCANNED':
      return { key: 'notScanned', confirmable: true, warnings: true, tone: 'warn' };
    default:
      return { key: 'clean', confirmable: true, warnings: false, tone: 'wait' };
  }
}

/** A translator for peerReview.copy (next-intl's, or createTranslator's in tests). */
export interface CopyT {
  (key: string, values?: Record<string, string | number>): string;
  has: (key: string) => boolean;
}

/** The scan report as lines for the editor, page by page. */
export function scanLines(report: CopyFile['anon_report'], t: CopyT): string[] {
  // i18n: t = peerReview.copy
  if (!report) return [];
  if (report.error) return [report.error];
  const kind = (k: string) => (t.has(`kinds.${k}`) ? t(`kinds.${k}`) : k);
  const hits = [...(report.hits ?? [])]
    .sort((a, b) => a.page - b.page)
    .map((h) => t('hit', { page: h.page, kind: kind(h.kind), excerpt: h.excerpt }));
  const blank = report.pages_without_text?.length
    ? [t('blankPages', { count: report.pages_without_text.length, pages: report.pages_without_text.join(', ') })]
    : [];
  return [...hits, ...blank];
}

// ── Invitations ─────────────────────────────────────────────────────────────

// An invitation's status is peerReview.status.<STATUS> in messages/en.json

export type AssignmentAction = 'cancel' | 'resend' | 'extend';

/** What the editor can do with an invitation now (P3 rules), in an open round. */
export function assignmentActions(a: Pick<Assignment, 'status'>, roundOpen: boolean): AssignmentAction[] {
  if (!roundOpen) return [];
  if (a.status === 'INVITED') return ['resend', 'cancel'];
  if (a.status === 'ACCEPTED') return ['extend', 'cancel'];
  return [];
}

/** The date to offer when extending: a week after the current due date, as yyyy-mm-dd. */
export function extendDefault(dueAt: string | null, today: Date = new Date()): string {
  const base = dueAt ? new Date(dueAt) : today;
  const from = base > today ? base : today;
  return new Date(from.getTime() + 7 * 86_400_000).toISOString().slice(0, 10);
}

/** End of that day, in UTC, as the API's due_at. */
export function dueAtFromDate(date: string): string {
  return `${date}T23:59:59Z`;
}

/** The 409 `confirm-needed` warnings of an invite, or null for any other error. */
export function inviteWarnings(err: unknown): string[] | null {
  const response = (err as { response?: { status?: number; data?: { detail?: unknown } } })?.response;
  const detail = response?.data?.detail as { type?: string; warnings?: unknown } | undefined;
  if (response?.status !== 409 || !detail?.type?.endsWith('/confirm-needed')) return null;
  return Array.isArray(detail.warnings) ? detail.warnings.map(String) : [];
}

/** The author's suggestions, split, each marked when already invited in this round. */
export function suggestionGroups(suggestions: readonly ReviewerSuggestion[], assignments: readonly Pick<Assignment, 'invited_email' | 'status'>[]) {
  const live = new Set(
    assignments
      .filter((a) => a.status === 'INVITED' || a.status === 'ACCEPTED' || a.status === 'SUBMITTED')
      .map((a) => a.invited_email.toLowerCase()),
  );
  const mark = (s: ReviewerSuggestion) => ({ ...s, invited: Boolean(s.email && live.has(s.email.toLowerCase())) });
  return {
    suggested: suggestions.filter((s) => s.kind === 'SUGGESTED').map(mark),
    excluded: suggestions.filter((s) => s.kind === 'EXCLUDED').map(mark),
  };
}

// ── Reviews (mirroring apps/api/app/peer_review/catalog.py) ─────────────────

// Recommendations are peerReview.recommendations.<ID> (useRecommendationLabel)

/** The rated questions in catalog order; their names are peerReview.questions.<id>. */
export const QUESTIONS: readonly { id: string }[] = [
  { id: 'originality' },
  { id: 'soundness' },
  { id: 'clarity' },
  { id: 'significance' },
];

/** The rated questions with their scores (1–5), in catalog order; unanswered ones left out. */
export function ratings(answers: Readonly<Record<string, number>>) {
  return QUESTIONS.filter((q) => typeof answers[q.id] === 'number').map((q) => ({ ...q, score: answers[q.id] }));
}

/** Submitted reviews first, then drafts; within each, the latest round first, then by alias. */
export function sortReviews(reviews: readonly Review[]): Review[] {
  const key = (r: Review) => [r.submitted_at ? 0 : 1, r.round_number, r.alias ?? r.reviewer_name] as const;
  return [...reviews].sort((a, b) => {
    const [x, y] = [key(a), key(b)];
    return x[0] - y[0] || y[1] - x[1] || x[2].localeCompare(y[2]);
  });
}
