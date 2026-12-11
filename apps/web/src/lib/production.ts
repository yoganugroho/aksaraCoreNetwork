/**
 * Production after acceptance (SPEC-production; task T6): the API's shapes
 * and the pure helpers the pages use. What a user may do comes from the API's
 * `actions` list, so the pages never offer what the server would refuse.
 */
import type { SubmissionRow } from './submissions';

export type Turn = 'editor' | 'author' | 'publishing';
export type Audience = 'staff' | 'author';

export type ProductionAction =
  | 'send_copyedit'
  | 'skip_copyedit'
  | 'approve_copyedit'
  | 'request_changes'
  | 'upload_galley'
  | 'request_proof'
  | 'approve_proof'
  | 'send_corrections'
  | 'sign_off';

export interface CopyeditRound {
  id: string;
  number: number;
  status: 'OPEN' | 'APPROVED' | 'CHANGES_REQUESTED';
  editor_file_id: string;
  editor_note: string;
  sent_at: string;
  answered_at: string | null;
  answer_note: string | null;
  author_file_id: string | null;
}

export interface Proof {
  id: string;
  galley_file_id: string;
  status: 'REQUESTED' | 'AUTHOR_APPROVED' | 'CORRECTIONS_SENT' | 'SIGNED_OFF';
  requested_at: string;
  author_answered_at: string | null;
  author_note: string | null;
  author_file_id: string | null;
  signed_off_at: string | null;
  override_reason: string | null; // staff only
}

export interface GalleyRow {
  file_id: string;
  original_filename: string;
  uploaded_at: string;
  current: boolean;
  signed_off: boolean;
}

export interface ProductionView {
  editorial_state: string;
  turn: Turn | null;
  since: string | null;
  skip: { skipped_at: string; note: string | null } | null;
  rounds: CopyeditRound[];
  galleys: GalleyRow[];
  proofs: Proof[];
  actions: ProductionAction[];
}

export interface Galley {
  file_id: string;
  original_filename: string;
  size_bytes: number | null;
  uploaded_at: string;
  warnings: string[];
}

export interface ProductionQueueRow extends SubmissionRow {
  turn: Turn | null;
  since: string | null;
}

const PRODUCTION_STATES = new Set(['ACCEPTED', 'IN_COPYEDIT', 'IN_PRODUCTION', 'SCHEDULED', 'PUBLISHED']);

/** Show production from acceptance on. */
export function inProduction(state: string): boolean {
  return PRODUCTION_STATES.has(state);
}

export function can(view: ProductionView | null, action: ProductionAction): boolean {
  return !!view && view.actions.includes(action);
}

/** Whose turn it is, as a key of production.turn ("author.staff": "Waiting for the author"). */
export function turnKey(view: ProductionView, audience: Audience): string | null {
  return view.turn ? `${view.turn}.${audience}` : null;
}

const DAY = 24 * 60 * 60 * 1000;

export function waitingDays(since: string | null, now: Date = new Date()): number | null {
  return since ? Math.floor((now.getTime() - new Date(since).getTime()) / DAY) : null;
}

// A copyedit round's status is production.roundStatus.<STATUS>, a proof's production.proofStatus.<STATUS>

/** The proof waiting for the author or the editor, if any. */
export function unfinishedProof(view: ProductionView): Proof | null {
  return view.proofs.find((p) => p.status === 'REQUESTED' || p.status === 'AUTHOR_APPROVED') ?? null;
}

/** Signing off before the author answered (after 14 days) needs a reason (decision 2). */
export function signOffNeedsReason(view: ProductionView): boolean {
  return unfinishedProof(view)?.status === 'REQUESTED';
}

export function currentGalley(view: ProductionView): GalleyRow | null {
  return view.galleys.find((g) => g.current) ?? null;
}
