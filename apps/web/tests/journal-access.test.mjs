// Role helpers from src/lib/journalAccess.ts, one test per row of the
// SPEC-journal-access R3 table. Run with: pnpm test
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  GRANTABLE_BY,
  STAFF_ROLES,
  canConfigureJournals,
  canEditJournal,
  canManageRole,
  canViewStaff,
  grantableRoles,
  journalRoles,
} from '../src/lib/journalAccess.ts';

const J = 'journal-a';
const OTHER = 'journal-b';

const member = (role, journalId = J) => ({
  roles: [],
  memberships: [{ journal_id: journalId, journal_name: 'A', role }],
});
const admin = { roles: ['SUPER_ADMIN'], memberships: [] };
const plain = { roles: [], memberships: [] };

test('GRANTABLE_BY matches the API permission table', () => {
  assert.deepEqual([...STAFF_ROLES], ['JOURNAL_MANAGER', 'EDITOR_IN_CHIEF', 'ASSOCIATE_EDITOR']);
  assert.deepEqual(GRANTABLE_BY, {
    JOURNAL_MANAGER: ['JOURNAL_MANAGER'],
    EDITOR_IN_CHIEF: ['JOURNAL_MANAGER'],
    ASSOCIATE_EDITOR: ['JOURNAL_MANAGER', 'EDITOR_IN_CHIEF'],
  });
});

test('edit journal settings: SUPER_ADMIN and that journal\'s manager only', () => {
  assert.equal(canEditJournal(admin, J), true);
  assert.equal(canEditJournal(member('JOURNAL_MANAGER'), J), true);
  assert.equal(canEditJournal(member('EDITOR_IN_CHIEF'), J), false);
  assert.equal(canEditJournal(member('ASSOCIATE_EDITOR'), J), false);
  assert.equal(canEditJournal(member('REVIEWER'), J), false);
  assert.equal(canEditJournal(plain, J), false);
});

test('view staff list: SUPER_ADMIN and every staff role', () => {
  assert.equal(canViewStaff(admin, J), true);
  assert.equal(canViewStaff(member('JOURNAL_MANAGER'), J), true);
  assert.equal(canViewStaff(member('EDITOR_IN_CHIEF'), J), true);
  assert.equal(canViewStaff(member('ASSOCIATE_EDITOR'), J), true);
  assert.equal(canViewStaff(member('REVIEWER'), J), false);
  assert.equal(canViewStaff(member('AUTHOR'), J), false);
  assert.equal(canViewStaff(plain, J), false);
});

test('add/remove JOURNAL_MANAGER and EDITOR_IN_CHIEF: SUPER_ADMIN and manager', () => {
  for (const target of ['JOURNAL_MANAGER', 'EDITOR_IN_CHIEF']) {
    assert.equal(canManageRole([], target, true), true);
    assert.equal(canManageRole(['JOURNAL_MANAGER'], target, false), true);
    assert.equal(canManageRole(['EDITOR_IN_CHIEF'], target, false), false);
    assert.equal(canManageRole(['ASSOCIATE_EDITOR'], target, false), false);
    assert.equal(canManageRole([], target, false), false);
  }
});

test('add/remove ASSOCIATE_EDITOR: SUPER_ADMIN, manager and EIC', () => {
  assert.equal(canManageRole([], 'ASSOCIATE_EDITOR', true), true);
  assert.equal(canManageRole(['JOURNAL_MANAGER'], 'ASSOCIATE_EDITOR', false), true);
  assert.equal(canManageRole(['EDITOR_IN_CHIEF'], 'ASSOCIATE_EDITOR', false), true);
  assert.equal(canManageRole(['ASSOCIATE_EDITOR'], 'ASSOCIATE_EDITOR', false), false);
});

test('non-staff roles are never granted through the staff page', () => {
  for (const target of ['REVIEWER', 'AUTHOR', 'SUPER_ADMIN']) {
    assert.equal(canManageRole(['JOURNAL_MANAGER'], target, false), false);
    assert.equal(canManageRole([], target, true), false);
  }
});

test('grantableRoles per caller', () => {
  assert.deepEqual(grantableRoles([], true), ['JOURNAL_MANAGER', 'EDITOR_IN_CHIEF', 'ASSOCIATE_EDITOR']);
  assert.deepEqual(grantableRoles(['JOURNAL_MANAGER'], false), ['JOURNAL_MANAGER', 'EDITOR_IN_CHIEF', 'ASSOCIATE_EDITOR']);
  assert.deepEqual(grantableRoles(['EDITOR_IN_CHIEF'], false), ['ASSOCIATE_EDITOR']);
  assert.deepEqual(grantableRoles(['ASSOCIATE_EDITOR'], false), []);
  assert.deepEqual(grantableRoles(['REVIEWER'], false), []);
});

test('a role held in another journal grants nothing here', () => {
  const managerElsewhere = member('JOURNAL_MANAGER', OTHER);
  assert.deepEqual(journalRoles(managerElsewhere, J), []);
  assert.equal(canEditJournal(managerElsewhere, J), false);
  assert.equal(canViewStaff(managerElsewhere, J), false);
  assert.equal(canEditJournal(managerElsewhere, OTHER), true);
});

test('missing or partial /auth/me data is treated as no access', () => {
  assert.equal(canEditJournal(null, J), false);
  assert.equal(canViewStaff(undefined, J), false);
  assert.equal(canViewStaff({ roles: [] }, J), false); // API without memberships
});

test('the Configure menu is for platform admins and journal staff only', () => {
  assert.equal(canConfigureJournals({ roles: ['SUPER_ADMIN'], memberships: [] }), true);
  for (const role of STAFF_ROLES) assert.equal(canConfigureJournals(member(role, OTHER)), true, role);
  assert.equal(canConfigureJournals({ roles: [], memberships: [{ journal_id: J, role: 'AUTHOR' }, { journal_id: J, role: 'REVIEWER' }] }), false);
  assert.equal(canConfigureJournals({ roles: [], memberships: [] }), false);
  assert.equal(canConfigureJournals(null), false);
});
