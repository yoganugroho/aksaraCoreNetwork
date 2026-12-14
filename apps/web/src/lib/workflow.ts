/**
 * Editorial workflow (SPEC-editorial-workflow, task W6): types and pure
 * helpers for the queue, desk review, editors, the submission check and
 * the timeline. No runtime imports, so tests/workflow.test.mjs loads it
 * directly; the API calls are in workflow-api.ts.
 */
import type { JournalRole, StaffMember, UserMe } from './api';
import type { SubmissionDetail, SubmissionRow } from './submissions';

// ── Types (mirroring apps/api/app/schemas/editorial_workflow.py) ────────────

export interface Editor {
  user_id: string;
  full_name: string;
  email: string;
  is_lead: boolean;
  assigned_at: string;
}

export interface QueueRow extends SubmissionRow {
  lead_editor_id: string | null;
  lead_editor_name: string | null;
}

export type QueueKey = 'needs_editor' | 'desk_review' | 'under_review' | 'awaiting_decision' | 'with_author';
export type Queue = Record<QueueKey, QueueRow[]>;

export type MessageKind = 'DESK_REJECT' | 'RETURN';

export interface DeskTemplate {
  id: string;
  kind: MessageKind;
  label: string;
}

export interface DeskMessage {
  id: string;
  version_id: string;
  kind: MessageKind;
  template_id: string;
  reasons: string[];
  body: string;
  sent_by_id: string | null;
  sent_at: string;
}

export type FlagGroup = 'completeness' | 'scope' | 'format';
export type FlagChoice = 'keep' | 'discard';

export interface Flag {
  group: FlagGroup;
  message: string;
  evidence: string | null;
}

export interface SubmissionCheck {
  run_id: string;
  version_number: number;
  status: 'SUCCEEDED' | 'FAILED' | 'REFUSED';
  reason: string | null;
  created_at: string;
  flags: Flag[];
  disposition: string;
  choices: FlagChoice[] | null;
}

export interface DeskContext {
  submission: SubmissionDetail;
  editors: Editor[];
  actions: string[];
  templates: DeskTemplate[];
  reasons: { id: string; label: string }[];
  messages: DeskMessage[];
  decisions: unknown[];
  submission_check: SubmissionCheck | null;
}

/** A staff timeline item is a whole event; an author's is a short one. */
export interface StaffTimelineItem {
  id: string;
  type: string;
  occurred_at: string;
  actor: { type: string; name: string | null };
  payload: Record<string, unknown>;
  payload_names: Record<string, string>;
}

export interface AuthorTimelineItem {
  type: string;
  occurred_at: string;
  actor_name: string | null;
}

export type Timeline =
  | { view: 'STAFF'; items: StaffTimelineItem[] }
  | { view: 'AUTHOR' | 'REVIEWER'; items: AuthorTimelineItem[] };

// ── States ──────────────────────────────────────────────────────────────────

// Staff state names are editorial.states.<STATE> in messages/en.json (useStaffStateLabel);
// the author's ("Returned to you") are states.<STATE>.

// ── Queue ───────────────────────────────────────────────────────────────────

/** The groups in display order; their names are editorial.queue.groups.<key>. */
export const QUEUE_GROUPS: readonly { key: QueueKey }[] = [
  { key: 'needs_editor' },
  { key: 'desk_review' },
  { key: 'under_review' },
  { key: 'awaiting_decision' },
  { key: 'with_author' },
];

/** The queue's groups in display order, each with its rows. */
export function queueSections(queue: Queue) {
  return QUEUE_GROUPS.map((g) => ({ ...g, rows: queue[g.key] ?? [] }));
}

// ── Who may do what (the API stays the authority) ──────────────────────────

type Me = Pick<UserMe, 'id' | 'roles' | 'memberships'> | null | undefined;

function rolesIn(me: Me, journalId: string): JournalRole[] {
  return (me?.memberships ?? []).filter((m) => m.journal_id === journalId).map((m) => m.role);
}

function isAdmin(me: Me): boolean {
  return me?.roles?.includes('SUPER_ADMIN') ?? false;
}

/** Assign, change the lead or remove editors: an EIC or manager (R2). */
export function canAssignEditors(me: Me, journalId: string): boolean {
  const roles = rolesIn(me, journalId);
  return isAdmin(me) || roles.includes('EDITOR_IN_CHIEF') || roles.includes('JOURNAL_MANAGER');
}

/** Desk review: the manuscript's handling editor or an EIC (R3). */
export function canDeskReview(me: Me, journalId: string, editors: readonly Pick<Editor, 'user_id'>[]): boolean {
  if (!me) return false;
  return rolesIn(me, journalId).includes('EDITOR_IN_CHIEF') || editors.some((e) => e.user_id === me.id);
}

/** Associate editors see their own manuscripts first ("mine"), as the API does. */
export function mineByDefault(me: Me, journalId: string): boolean {
  const roles = rolesIn(me, journalId);
  return roles.includes('ASSOCIATE_EDITOR') && !roles.includes('EDITOR_IN_CHIEF') && !roles.includes('JOURNAL_MANAGER');
}

/** Staff who can handle a manuscript and aren't on it yet, one row per person, by name. */
export function editorCandidates(staff: readonly StaffMember[], editors: readonly Pick<Editor, 'user_id'>[]) {
  const taken = new Set(editors.map((e) => e.user_id));
  const seen = new Map<string, { user_id: string; full_name: string; email: string }>();
  for (const m of staff) {
    if (m.role !== 'ASSOCIATE_EDITOR' && m.role !== 'EDITOR_IN_CHIEF') continue;
    if (taken.has(m.user.id) || seen.has(m.user.id)) continue;
    seen.set(m.user.id, { user_id: m.user.id, full_name: m.user.full_name, email: m.user.email });
  }
  return [...seen.values()].sort((a, b) => a.full_name.localeCompare(b.full_name));
}

// ── Desk actions ────────────────────────────────────────────────────────────

/** A desk action; its label and hint are editorial.desk.actions.<id>. */
export interface DeskAction {
  id: string;
  /** A message to the author (reject, return) or a plain confirmation. */
  message: MessageKind | null;
}

const DESK_ACTIONS: readonly DeskAction[] = [
  { id: 'send_to_review', message: null },
  { id: 'return', message: 'RETURN' },
  { id: 'desk_reject', message: 'DESK_REJECT' },
  { id: 'go_to_decision', message: null },
];

/** The actions the API allows now, in display order; unknown ids are left out. */
export function deskActions(allowed: readonly string[]): DeskAction[] {
  return DESK_ACTIONS.filter((a) => allowed.includes(a.id));
}

export function templatesFor(templates: readonly DeskTemplate[], kind: MessageKind): DeskTemplate[] {
  return templates.filter((t) => t.kind === kind);
}

// ── Submission check ────────────────────────────────────────────────────────

/** Flag groups in display order; their names are editorial.check.groups.<key>. */
export const FLAG_GROUPS: readonly { key: FlagGroup }[] = [
  { key: 'completeness' },
  { key: 'scope' },
  { key: 'format' },
];

/** Flags by group, each with its index in the run (choices are by index). */
export function flagsByGroup(flags: readonly Flag[]) {
  return FLAG_GROUPS.map((g) => ({
    ...g,
    flags: flags.map((flag, index) => ({ flag, index })).filter((x) => x.flag.group === g.key),
  })).filter((g) => g.flags.length > 0);
}

/** Every flag has a choice: the review can be saved. */
export function choicesComplete(choices: readonly (FlagChoice | null)[], flagCount: number): boolean {
  return choices.length === flagCount && choices.every((c) => c === 'keep' || c === 'discard');
}

const REFUSALS = new Set([
  'ai-disabled',
  'journal-ai-off',
  'assistant-not-allowed',
  'no-author-consent',
  'no-journal-key',
  'provider-not-allowed',
]);

/** Why a check didn't run, as a key of editorial.check.refusals (`other` for an unknown reason). */
export function refusalKey(reason: string | null): string {
  return reason && REFUSALS.has(reason) ? reason : 'other';
}

// ── Timeline ────────────────────────────────────────────────────────────────

/** A translator for timeline (next-intl's, or createTranslator's in tests). */
export interface TimelineT {
  (key: string, values?: Record<string, string | number>): string;
  has: (key: string) => boolean;
}

export interface TimelineEntry {
  key: string;
  at: string;
  text: string;
}

function sentence(
  t: TimelineT,
  type: string,
  actor: string | null,
  payload: Record<string, unknown>,
  names: Record<string, string>,
): string {
  // i18n: t = timeline
  const k = type.replaceAll('.', '_'); // a message key can't hold a dot
  if (!t.has(`events.${k}.passive`)) return actor ? t('unknown', { actor, type }) : type;
  const values = {
    actor: actor ?? '',
    editor: names.editor_id ?? t('someEditor'),
    number: payload.number != null ? String(payload.number) : 'none',
    lead: payload.is_lead ? 'yes' : 'no',
    free: payload.free ? 'yes' : 'no',
    decision: typeof payload.type === 'string' ? payload.type : 'other',
  };
  return actor && t.has(`events.${k}.active`) ? t(`events.${k}.active`, values) : t(`events.${k}.passive`, values);
}

/** One readable line per item, oldest first, whichever view the API sent. */
export function timelineEntries(timeline: Timeline, t: TimelineT): TimelineEntry[] {
  // i18n: t = timeline
  const entries =
    timeline.view === 'STAFF'
      ? timeline.items.map((e) => ({
          key: e.id,
          at: e.occurred_at,
          text: sentence(t, e.type, e.actor.name ?? (e.actor.type === 'SYSTEM' ? null : t('formerUser')), e.payload, e.payload_names),
        }))
      : timeline.items.map((e, i) => ({
          key: `${e.type}-${e.occurred_at}-${i}`,
          at: e.occurred_at,
          text: sentence(t, e.type, e.actor_name, {}, {}),
        }));
  return entries.sort((a, b) => a.at.localeCompare(b.at));
}

/** Show the "Run submission check" button: the journal's policy allows the assistant. */
export function submissionCheckAllowed(policy: { ai_enabled: boolean; allowed_assistants: readonly string[] } | null): boolean {
  return Boolean(policy?.ai_enabled && policy.allowed_assistants.includes('SUBMISSION_CHECK'));
}
