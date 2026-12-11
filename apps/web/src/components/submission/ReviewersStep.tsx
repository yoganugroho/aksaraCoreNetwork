'use client';

/** Reviewers (journal toggle): suggest reviewers, or ask that some are not invited. Editors only see these. */
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import { fieldErrors } from '@/lib/journal-settings';
import type { ReviewerSuggestion } from '@/lib/submissions';
import { submissionsApi } from '@/lib/submissions-api';
import type { StepProps } from './SubmissionWizard';

export default function ReviewersStep({ draft, reload, locked }: StepProps) {
  const t = useTranslations('submissions.reviewers');
  const tc = useTranslations('common');
  const [rows, setRows] = useState<ReviewerSuggestion[]>(draft.reviewer_suggestions);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const update = (i: number, patch: Partial<ReviewerSuggestion>) =>
    setRows(rows.map((r, k) => (k === i ? { ...r, ...patch } : r)));

  const save = async () => {
    setSaving(true);
    setErrors({});
    setMessage(null);
    try {
      await submissionsApi.putSuggestions(
        draft.id,
        rows.map((r) => ({ ...r, email: r.email?.trim() || null, reason: r.reason?.trim() || null })),
      );
      await reload();
      setMessage(tc('saved'));
    } catch (err) {
      const found = fieldErrors(err);
      setErrors(found);
      setMessage(Object.keys(found).length ? t('needFixing') : apiErrorMessage(err, tc('saveFailed')));
    } finally {
      setSaving(false);
    }
  };

  const section = (kind: ReviewerSuggestion['kind'], title: string, hint: string) => (
    <fieldset>
      <legend className="label-base">{title}</legend>
      <p className="text-xs text-text-muted">{hint}</p>
      {rows.map((r, i) => r.kind === kind && (
        <div key={i} className="grid gap-2 sm:grid-cols-3 mt-2">
          <input aria-label={t('nameLabel', { section: title })} className="input-base" placeholder={t('name')} value={r.name} disabled={locked}
            onChange={(e) => update(i, { name: e.target.value })} />
          <input aria-label={t('emailLabel', { section: title })} type="email" className="input-base" placeholder={t('emailOptional')}
            value={r.email ?? ''} disabled={locked} onChange={(e) => update(i, { email: e.target.value })} />
          <div className="flex gap-2">
            <input aria-label={t('reasonLabel', { section: title })} className="input-base flex-1" placeholder={t('reasonOptional')}
              value={r.reason ?? ''} disabled={locked} onChange={(e) => update(i, { reason: e.target.value })} />
            {!locked && <button type="button" className="btn-ghost text-sm" onClick={() => setRows(rows.filter((_, k) => k !== i))}>{tc('remove')}</button>}
          </div>
          {errors[`reviewer_suggestions.${i}.name`] && (
            <p role="alert" className="text-xs text-danger sm:col-span-3">{errors[`reviewer_suggestions.${i}.name`]}</p>
          )}
        </div>
      ))}
      {!locked && (
        <button type="button" className="btn-ghost text-sm mt-2"
          onClick={() => setRows([...rows, { kind, name: '', email: null, reason: null }])}>
          {tc('add')}
        </button>
      )}
    </fieldset>
  );

  return (
    <div className="space-y-6">
      <p className="text-sm text-text-muted">{t('intro')}</p>
      {section('SUGGESTED', t('suggested'), t('suggestedHint'))}
      {section('EXCLUDED', t('excluded'), t('excludedHint'))}
      {errors.reviewer_suggestions && <p role="alert" className="text-xs text-danger">{errors.reviewer_suggestions}</p>}
      {!locked && (
        <div className="flex items-center gap-3">
          <button type="button" className="btn-primary" onClick={save} disabled={saving}>
            {saving ? tc('saving') : t('save')}
          </button>
          {message && <p role="status" className="text-sm text-text-muted">{message}</p>}
        </div>
      )}
    </div>
  );
}
