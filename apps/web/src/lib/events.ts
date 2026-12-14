/**
 * Event log helpers for the journal Activity page (SPEC-events R6, R7).
 * No runtime imports, so tests/events.test.mjs can load this file directly;
 * the wording comes through a translator for `activity`.
 */
import type { EventActor, JournalEvent } from './api';

/** The activity filters; their names are activity.filters.<id>. */
export const EVENT_TYPE_FILTERS: readonly { id: string; prefix: string }[] = [
  { id: 'all', prefix: '' },
  { id: 'staff', prefix: 'journal_access.membership' },
];

export const EVENTS_PAGE_SIZE = 50;

/** A translator for activity (next-intl's, or createTranslator's in tests). */
export interface ActivityT {
  (key: string, values?: Record<string, string>): string;
  has: (key: string) => boolean;
}

/** Who did it, for display. A user whose name wasn't found is shown generically. */
export function actorLabel(actor: EventActor, t: ActivityT): string {
  // i18n: t = activity
  if (actor.name) return actor.name;
  if (actor.type === 'SYSTEM') return t('actor.system');
  if (actor.type === 'AGENT') return t('actor.agent');
  return t('actor.former');
}

/** A readable sentence for an event; an unknown type renders as its type name. */
export function eventSentence(event: JournalEvent, t: ActivityT): string {
  // i18n: t = activity
  const k = event.type.replaceAll('.', '_'); // a message key can't hold a dot
  if (!t.has(`events.${k}`)) return event.type;
  const value = event.payload?.role;
  const role =
    typeof value !== 'string'
      ? t('aRole')
      : t.has(`rolesInSentence.${value}`) ? t(`rolesInSentence.${value}`) : value.toLowerCase();
  return t(`events.${k}`, {
    actor: actorLabel(event.actor, t),
    person: event.payload_names?.user_id ?? t('formerUser'),
    role,
    // For the select messages: an indexer, how a pool reviewer came, a pool message
    target: String(event.payload?.target ?? 'other'),
    via: String(event.payload?.via ?? 'other'),
    message: String(event.payload?.type ?? 'other').replaceAll('.', '_'),
  });
}
