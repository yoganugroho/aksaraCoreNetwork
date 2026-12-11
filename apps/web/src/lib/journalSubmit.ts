/**
 * Who may use the submit wizard for a journal named in `?journal=`.
 *
 * The API has no journal submission yet (the `submissions` module isn't
 * specced), so the wizard still saves a personal manuscript. These checks
 * keep the journal-facing flow honest: only an open journal, and only a
 * confirmed address (SPEC-identity R3).
 */
import type { PublicJournal, UserMe } from './api';

export type JournalLookup =
  | { status: 'loading' }
  | { status: 'not-found' }
  | { status: 'error' }
  | { status: 'ok'; journal: Pick<PublicJournal, 'name' | 'open_for_submissions'> };

export type SubmitBlock = 'not-found' | 'error' | 'closed' | 'unverified';

/** Why the upload step isn't shown (worded as submissions.start.block.<reason>), or null when allowed. */
export function journalSubmitBlock(
  lookup: JournalLookup,
  user: Pick<UserMe, 'is_verified'> | null,
): SubmitBlock | null {
  switch (lookup.status) {
    case 'loading':
      return null;
    case 'not-found':
    case 'error':
      return lookup.status;
    case 'ok':
      if (!lookup.journal.open_for_submissions) return 'closed';
      if (user && !user.is_verified) return 'unverified';
      return null;
  }
}
