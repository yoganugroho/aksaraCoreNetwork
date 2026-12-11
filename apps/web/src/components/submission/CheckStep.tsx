'use client';

/**
 * Check and submit (R7): agree to the license and submit. A 422 lists every
 * missing thing, each linked to its step; an unverified account gets the
 * same sentence as the dashboard banner.
 */
import { useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import {
  type CheckError,
  missingComponents,
  problemErrors,
  problemType,
  type Step,
  stepForError,
  type SubmitResult,
} from '@/lib/submissions';
import { submissionsApi } from '@/lib/submissions-api';
import type { StepProps } from './SubmissionWizard';

export default function CheckStep({ draft, reload, locked }: StepProps) {
  const t = useTranslations('submissions');
  const [agreed, setAgreed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failures, setFailures] = useState<CheckError[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<SubmitResult | null>(null);
  const primary = draft.texts.find((x) => x.language === draft.journal.primary_language);
  const missing = missingComponents(draft.journal.blind_mode, draft.files);

  const submit = async () => {
    setBusy(true);
    setFailures([]);
    setError(null);
    try {
      setResult((await submissionsApi.submit(draft.id)).data);
      await reload();
    } catch (err) {
      if (problemType(err) === 'email-not-verified') {
        setError(t('check.notVerified'));
      } else {
        const found = problemErrors(err);
        setFailures(found);
        if (!found.length) setError(apiErrorMessage(err, t('check.failed')));
      }
    } finally {
      setBusy(false);
    }
  };

  const byStep = failures.reduce<Partial<Record<Step, CheckError[]>>>((acc, f) => {
    const step = stepForError(f);
    (acc[step] ??= []).push(f);
    return acc;
  }, {});

  if (result) {
    return result.waiting_for_coauthors ? (
      <p role="status" className="notice notice-info">
        {t('check.waiting', { journal: draft.journal.name })}
      </p>
    ) : (
      <p role="status" className="notice notice-success">
        {t.rich('check.submitted', { journal: draft.journal.name, number: result.display_number ?? '', strong: (chunks) => <strong>{chunks}</strong> })}
      </p>
    );
  }

  return (
    <div className="space-y-6">
      <dl className="grid gap-2 text-sm sm:grid-cols-[10rem_1fr]">
        <dt className="text-text-muted">{t('check.title')}</dt>
        <dd>{primary?.title || <em>{t('check.missing')}</em>}</dd>
        <dt className="text-text-muted">{t('check.authors')}</dt>
        <dd>{draft.contributors.map((c) => c.display_name).join(', ') || <em>{t('check.none')}</em>}</dd>
        <dt className="text-text-muted">{t('check.files')}</dt>
        <dd>{t('check.filesCount', { count: draft.files.length })}{missing.length > 0 && t('check.stillNeeded', { count: missing.length })}</dd>
      </dl>

      {!locked && (
        <>
          {draft.journal.license && (
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />
              <span>
                {t.rich('check.agree', {
                  license: draft.journal.license.name,
                  link: (chunks) => (
                    <a href={draft.journal.license!.url} className="underline" target="_blank" rel="noreferrer">
                      {chunks}
                    </a>
                  ),
                })}
              </span>
            </label>
          )}
          <button type="button" className="btn-primary" onClick={submit} disabled={busy || (Boolean(draft.journal.license) && !agreed)}>
            {busy ? t('check.submitting') : t('check.submit', { journal: draft.journal.name })}
          </button>
        </>
      )}

      {error && <p role="alert" className="notice notice-warning">{error}</p>}
      {failures.length > 0 && (
        <div role="alert" className="notice notice-danger">
          <p className="font-medium mb-2">{t('check.stillMissing')}</p>
          <ul className="space-y-2 text-sm">
            {Object.entries(byStep).map(([step, items]) => (
              <li key={step}>
                <Link href={`/dashboard/submissions/${draft.id}/edit?step=${step}`} className="underline font-medium">
                  {t(`steps.${step as Step}`)}
                </Link>
                <ul className="list-disc pl-5">
                  {items!.map((f, i) => <li key={i}>{f.message}</li>)}
                </ul>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
