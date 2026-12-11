/**
 * ORCID linking helpers (SPEC-identity R4). ORCID is not a way to sign in;
 * a signed-in user links an iD from their settings. No runtime imports, so
 * tests/orcid.test.mjs can load this file directly.
 */

export type OrcidOutcome = 'failed' | 'taken' | 'linked';

/** The text is `orcid.<outcome>` in messages/en.json. */
export interface OrcidMessage {
  tone: 'danger' | 'success';
  outcome: OrcidOutcome;
}

// The ?orcid= values the API redirects to /dashboard/settings with. Every bad
// state, ORCID error or failed exchange is "failed".
const MESSAGES: Record<string, OrcidMessage> = {
  failed: { tone: 'danger', outcome: 'failed' },
  taken: { tone: 'danger', outcome: 'taken' },
  linked: { tone: 'success', outcome: 'linked' },
};

export function orcidMessage(outcome: string | null): OrcidMessage | null {
  return (outcome && Object.hasOwn(MESSAGES, outcome) && MESSAGES[outcome]) || null;
}

/** Where the browser goes to start linking (a top-level navigation, not a fetch). */
export function orcidStartUrl(apiUrl: string): string {
  return `${apiUrl.replace(/\/+$/, '')}/auth/orcid/login`;
}
