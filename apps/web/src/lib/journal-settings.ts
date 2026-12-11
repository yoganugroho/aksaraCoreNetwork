/**
 * Journal settings page helpers (SPEC-journal-setup R4, R6). No runtime
 * imports, so tests/journal-settings.test.mjs can load this file directly.
 */
import type { JournalSettings, JournalSettingsUpdate } from './api';

export type SectionId = 'profile' | 'languages' | 'review' | 'ai';
type Field = keyof JournalSettingsUpdate;

/** Each section's fields; its name is journalSettings.sections.<id>. */
export const SECTIONS: Readonly<Record<SectionId, { fields: readonly Field[] }>> = {
  profile: {
    fields: [
      'name',
      'short_name',
      'description',
      'scope',
      'publisher',
      'issn_print',
      'issn_online',
      'contact_email',
      'author_guidelines',
      'review_guidelines',
    ],
  },
  languages: {
    fields: ['primary_language', 'other_languages', 'default_license'],
  },
  review: {
    fields: [
      'blind_mode',
      'reviewers_per_paper',
      'review_days',
      'allow_suggested_reviewers',
      'require_coauthor_confirmation',
    ],
  },
  ai: {
    fields: [
      'ai_enabled',
      'allowed_assistants',
      'allowed_providers',
      'ai_local_only',
      'author_disclosure_required',
      'author_consent_required',
    ],
  },
};

// A field's label is journalSettings.fields.<field> in messages/en.json

// Optional text fields: a blank input is saved as "not set".
const NULLABLE_TEXT = new Set<Field>([
  'description',
  'scope',
  'review_guidelines',
  'publisher',
  'issn_print',
  'issn_online',
  'contact_email',
  'author_guidelines',
  'primary_language',
  'default_license',
]);

/** The PATCH body for one section: its fields from the draft. */
export function sectionPayload(section: SectionId, draft: Partial<JournalSettings>): JournalSettingsUpdate {
  const body: Record<string, unknown> = {};
  for (const field of SECTIONS[section].fields) {
    if (!(field in draft)) continue;
    const value = draft[field];
    body[field] = NULLABLE_TEXT.has(field) && typeof value === 'string' && !value.trim() ? null : value;
  }
  return body as JournalSettingsUpdate;
}

/**
 * Field -> message from a refused save: the settings problem's `errors`
 * list, or FastAPI's own 422 list for a value of the wrong type.
 */
export function fieldErrors(err: unknown): Record<string, string> {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  const out: Record<string, string> = {};
  if (Array.isArray(detail)) {
    for (const e of detail as { loc?: unknown[]; msg?: string }[]) {
      const field = e.loc?.[e.loc.length - 1];
      if (typeof field === 'string' && e.msg) out[field] = e.msg;
    }
  } else if (detail && typeof detail === 'object') {
    for (const e of ((detail as { errors?: { field: string; message: string }[] }).errors ?? [])) {
      out[e.field] = e.message;
    }
  }
  return out;
}

type Policy = Pick<
  JournalSettings,
  | 'ai_enabled'
  | 'allowed_assistants'
  | 'allowed_providers'
  | 'ai_local_only'
  | 'author_disclosure_required'
  | 'author_consent_required'
>;

/**
 * The policy in plain words, as authors see it on the public page. In
 * English (journalSettings.policy) it must match ai_policy_summary in apps/api/app/journal_setup/service.py; the
 * public page shows it in the page's language, the settings page previews unsaved choices.
 */
export function aiPolicySummary(
  policy: Policy,
  assistantNames: Readonly<Record<string, string>>,
  t: (key: string, values?: Record<string, string>) => string,
): string[] {
  // i18n: t = journalSettings.policy
  const lines: string[] = [];
  if (!policy.ai_enabled) {
    lines.push(t('off'));
  } else {
    const names = policy.allowed_assistants.map((a) => assistantNames[a] ?? a).join(', ');
    lines.push(t('usedFor', { names }));
    if (policy.ai_local_only) {
      lines.push(t('localOnly'));
    } else {
      lines.push(t('providers', { providers: policy.allowed_providers.join(', ') }));
    }
    if (policy.author_consent_required) {
      lines.push(t('consent'));
    }
  }
  if (policy.author_disclosure_required) {
    lines.push(t('disclosure'));
  }
  return lines;
}
