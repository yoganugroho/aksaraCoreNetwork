/**
 * Journal role helpers: which controls to show for the current user.
 *
 * Mirrors the permission table in apps/api/app/core/permissions.py
 * (SPEC-journal-access R3). The API stays the authority; these only hide
 * actions it would reject with 403.
 */
import type { JournalRole, UserMe } from './api';

// Roles managed through the journal staff page. REVIEWER and AUTHOR
// memberships come from the peer-review and submissions workflows.
export const STAFF_ROLES: readonly JournalRole[] = [
  'JOURNAL_MANAGER',
  'EDITOR_IN_CHIEF',
  'ASSOCIATE_EDITOR',
];

// Staff role -> journal roles allowed to add or remove it. SUPER_ADMIN may
// manage every staff role.
export const GRANTABLE_BY: Readonly<Record<string, readonly JournalRole[]>> = {
  JOURNAL_MANAGER: ['JOURNAL_MANAGER'],
  EDITOR_IN_CHIEF: ['JOURNAL_MANAGER'],
  ASSOCIATE_EDITOR: ['JOURNAL_MANAGER', 'EDITOR_IN_CHIEF'],
};

/** Every role, highest first (the order is the rank); each one's name is roles.<ROLE>. */
export const ROLE_ORDER: readonly JournalRole[] = [
  'SUPER_ADMIN',
  'PUBLISHER_ADMIN',
  'JOURNAL_MANAGER',
  'EDITOR_IN_CHIEF',
  'ASSOCIATE_EDITOR',
  'REVIEWER',
  'AUTHOR',
];

type Me = Pick<UserMe, 'roles' | 'memberships'> | null | undefined;

function isPlatformAdmin(me: Me): boolean {
  return me?.roles?.includes('SUPER_ADMIN') ?? false;
}

/** The roles the user holds in this journal (not platform roles). */
export function journalRoles(me: Me, journalId: string): JournalRole[] {
  return (me?.memberships ?? []).filter((m) => m.journal_id === journalId).map((m) => m.role);
}

/** The Configure menu (Journal specs): SUPER_ADMIN, or staff in any journal. */
export function canConfigureJournals(me: Me): boolean {
  return isPlatformAdmin(me) || (me?.memberships ?? []).some((m) => STAFF_ROLES.includes(m.role));
}

/** Edit journal settings: SUPER_ADMIN, or this journal's manager. */
export function canEditJournal(me: Me, journalId: string): boolean {
  return isPlatformAdmin(me) || journalRoles(me, journalId).includes('JOURNAL_MANAGER');
}

/** Run issues and articles (SPEC-publishing R1): SUPER_ADMIN, the journal manager or an editor-in-chief. */
export function canRunIssues(me: Me, journalId: string): boolean {
  const roles = journalRoles(me, journalId);
  return isPlatformAdmin(me) || roles.includes('JOURNAL_MANAGER') || roles.includes('EDITOR_IN_CHIEF');
}

/** See the staff list: SUPER_ADMIN, or any staff role in this journal. */
export function canViewStaff(me: Me, journalId: string): boolean {
  return isPlatformAdmin(me) || journalRoles(me, journalId).some((r) => STAFF_ROLES.includes(r));
}

/** Read the journal's event log: SUPER_ADMIN, or this journal's manager or editor-in-chief. */
export function canViewActivity(me: Me, journalId: string): boolean {
  if (isPlatformAdmin(me)) return true;
  const roles = journalRoles(me, journalId);
  return roles.includes('JOURNAL_MANAGER') || roles.includes('EDITOR_IN_CHIEF');
}

/** Manage the journal's AI provider keys: SUPER_ADMIN, or this journal's manager. */
export function canManageJournalAI(me: Me, journalId: string): boolean {
  return canEditJournal(me, journalId);
}

/** Read the journal's AI ledger: SUPER_ADMIN, or this journal's manager or editor-in-chief. */
export function canViewAILedger(me: Me, journalId: string): boolean {
  return canViewActivity(me, journalId);
}

/** Whether a caller holding myRoles in a journal may add or remove target there. */
export function canManageRole(
  myRoles: readonly JournalRole[],
  target: JournalRole,
  platformAdmin: boolean,
): boolean {
  if (!STAFF_ROLES.includes(target)) return false;
  if (platformAdmin) return true;
  return GRANTABLE_BY[target].some((r) => myRoles.includes(r));
}

/** Staff roles the caller may grant, in display order. */
export function grantableRoles(myRoles: readonly JournalRole[], platformAdmin: boolean): JournalRole[] {
  return STAFF_ROLES.filter((r) => canManageRole(myRoles, r, platformAdmin));
}

/** A journal's dashboard sections the user may open, in menu order (`label`: a key under journal.sections). */
export function journalSections(me: Me, journalId: string): { href: string; label: string }[] {
  const base = `/dashboard/journals/${journalId}`;
  return [
    canViewStaff(me, journalId) && { href: `${base}/queue`, label: 'queue' },
    canViewStaff(me, journalId) && { href: `${base}/production`, label: 'production' },
    canRunIssues(me, journalId) && { href: `${base}/issues`, label: 'issues' },
    canViewStaff(me, journalId) && { href: `${base}/submissions`, label: 'submissions' },
    canViewStaff(me, journalId) && { href: `${base}/staff`, label: 'staff' },
    canViewStaff(me, journalId) && { href: `${base}/settings`, label: 'settings' }, // read-only unless canEditJournal
    canViewStaff(me, journalId) && { href: `${base}/site`, label: 'site' },
    canEditJournal(me, journalId) && { href: `${base}/indexing`, label: 'indexing' },
    canEditJournal(me, journalId) && { href: `${base}/imports`, label: 'imports' },
    canViewActivity(me, journalId) && { href: `${base}/activity`, label: 'activity' },
    canManageJournalAI(me, journalId) && { href: `${base}/ai`, label: 'ai' },
  ].filter(Boolean) as { href: string; label: string }[];
}
