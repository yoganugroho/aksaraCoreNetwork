/**
 * Decisions (SPEC-decisions, task D7): types and pure helpers for the
 * decision page, the letter editor and the author's letters. No runtime
 * imports, so tests/decisions.test.mjs loads it directly; the API calls are
 * in decisions-api.ts. The API stays the authority on every rule.
 */
import type { UserMe } from './api';
import type { ReviewFile, Review } from './peer-review';

// ── Types (mirroring apps/api/app/schemas/decisions.py) ─────────────────────

export type DecisionType = 'ACCEPT' | 'MINOR_REVISION' | 'MAJOR_REVISION' | 'REJECT';
export type DeciderRole = 'EIC' | 'HANDLING_EDITOR';

export interface ContextReview extends Omit<Review, 'attachments'> {
  review_id: string;
  version_number: number;
  attachments: ReviewFile[];
}

export interface Draft {
  id: string;
  type: DecisionType;
  status: 'DRAFT' | 'SENT';
  included_review_ids: string[];
  revision_due_on: string | null;
  letter_text: string | null;
  attachments: ReviewFile[];
}

export interface SentDecision {
  id: string;
  type: DecisionType;
  version_number: number;
  letter_text: string | null;
  included_review_ids: string[];
  revision_due_on: string | null;
  sent_by: string | null;
  sent_at: string;
}

export interface Recommendation {
  id: string;
  type: DecisionType;
  note: string;
  recommended_by: string | null;
  recommended_at: string;
}

export interface DecisionVersion {
  number: number;
  submitted_at: string | null;
  response_to_reviewers: string | null;
  response_files: ReviewFile[];
}

export interface DecisionContext {
  draft: Draft | null;
  ai_draft_offered: boolean;
  reviews: ContextReview[];
  recommendation_counts: { round_number: number; counts: Record<string, number> }[];
  decisions: SentDecision[];
  recommendations: Recommendation[];
  versions: DecisionVersion[];
}

export interface DraftFields {
  type: DecisionType;
  included_review_ids: string[];
  revision_due_on: string | null;
  letter_text?: string | null;
}

export interface Preview {
  subject: string;
  letter_text: string;
  revision_due_on: string | null;
  reviews: { review_id: string; alias: string }[];
  attachments: ReviewFile[];
}

/** A sent decision as the author gets it (R6): reviews by alias only. */
export interface AuthorDecision {
  id: string;
  type: DecisionType;
  version_number: number;
  letter_text: string | null;
  revision_due_on: string | null;
  sent_at: string | null;
  reviews: { alias: string; comments_to_author: string | null }[];
  attachments: ReviewFile[];
}

// ── The types, as the API catalog has them (decisions 1 and 6) ──────────────

/** A decision type; its name is decisions.types.<id> (useDecisionTypeLabel). */
export interface TypeInfo {
  id: DecisionType;
  roles: readonly DeciderRole[];
  dueDays: number | null;
}

export const DECISION_TYPES: readonly TypeInfo[] = [
  { id: 'ACCEPT', roles: ['EIC'], dueDays: null },
  { id: 'MINOR_REVISION', roles: ['HANDLING_EDITOR', 'EIC'], dueDays: 14 },
  { id: 'MAJOR_REVISION', roles: ['HANDLING_EDITOR', 'EIC'], dueDays: 60 },
  { id: 'REJECT', roles: ['EIC'], dueDays: null },
];

const BY_ID = new Map(DECISION_TYPES.map((t) => [t.id as string, t]));

export function isRevision(id: string): boolean {
  return BY_ID.get(id)?.dueDays != null;
}

// ── Who may do what ─────────────────────────────────────────────────────────

type Me = Pick<UserMe, 'id' | 'memberships'> | null | undefined;

/** An EIC of the journal, and the manuscript's handling editor (an assigned editor). */
export function deciderRoles(me: Me, journalId: string, editors: readonly { user_id: string }[]): DeciderRole[] {
  if (!me) return [];
  const roles: DeciderRole[] = [];
  if ((me.memberships ?? []).some((m) => m.journal_id === journalId && m.role === 'EDITOR_IN_CHIEF')) roles.push('EIC');
  if (editors.some((e) => e.user_id === me.id)) roles.push('HANDLING_EDITOR');
  return roles;
}

/** Send it, recommend it (a handling editor without the role), or neither. */
export function actionFor(type: string, roles: readonly DeciderRole[]): 'send' | 'recommend' | null {
  const t = BY_ID.get(type);
  if (t && t.roles.some((r) => roles.includes(r))) return 'send';
  return roles.includes('HANDLING_EDITOR') ? 'recommend' : null;
}

export function sendableTypes(roles: readonly DeciderRole[]): TypeInfo[] {
  return DECISION_TYPES.filter((t) => actionFor(t.id, roles) === 'send');
}

export function recommendableTypes(roles: readonly DeciderRole[]): TypeInfo[] {
  return DECISION_TYPES.filter((t) => actionFor(t.id, roles) === 'recommend');
}

// ── The draft ───────────────────────────────────────────────────────────────

/** The type's default due date (YYYY-MM-DD, counted in UTC as the API does), or null. */
export function defaultDueDate(type: string, today: Date = new Date()): string | null {
  const days = BY_ID.get(type)?.dueDays;
  if (days == null) return null;
  const d = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() + days));
  return d.toISOString().slice(0, 10);
}

type RoundReview = Pick<ContextReview, 'review_id' | 'round_number' | 'alias'>;

/** Reviews grouped by round, latest round first, by alias within a round. */
export function reviewsByRound<R extends RoundReview>(reviews: readonly R[]): { round: number; reviews: R[] }[] {
  const rounds = [...new Set(reviews.map((r) => r.round_number))].sort((a, b) => b - a);
  return rounds.map((round) => ({
    round,
    reviews: reviews
      .filter((r) => r.round_number === round)
      .sort((a, b) => (a.alias ?? '').localeCompare(b.alias ?? '', undefined, { numeric: true })),
  }));
}

/** What a new draft includes unless the editor changes it: the latest round's reviews. */
export function defaultIncluded(reviews: readonly RoundReview[]): string[] {
  const [latest] = reviewsByRound(reviews);
  return latest ? latest.reviews.map((r) => r.review_id) : [];
}

/** A translator for decisions (next-intl's, or createTranslator's in tests). */
export interface DecisionsT {
  (key: string, values?: Record<string, string | number>): string;
  has: (key: string) => boolean;
}

/** "2 Accept · 1 Major revision": a round's recommendations, most first. */
export function countsLine(counts: Record<string, number>, t: DecisionsT): string {
  // i18n: t = decisions
  const name = (type: string) =>
    type === 'null' ? t('noRecommendation') : t.has(`types.${type}`) ? t(`types.${type}`) : type;
  const parts = Object.entries(counts)
    .sort((a, b) => b[1] - a[1])
    .map(([type, n]) => t('count', { n, type: name(type) }));
  return parts.length ? parts.join(' · ') : t('noneYet');
}
