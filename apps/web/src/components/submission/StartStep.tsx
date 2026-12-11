'use client';

/** Start (R1, R6): the journal's AI policy in plain words, and consent when asked. */
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import { submissionsApi } from '@/lib/submissions-api';
import type { StepProps } from './SubmissionWizard';

export default function StartStep({ draft, reload, locked }: StepProps) {
  const { journal } = draft;
  const t = useTranslations('submissions.start');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const agree = async () => {
    setBusy(true);
    setError(null);
    try {
      await submissionsApi.consent(draft.id);
      await reload();
    } catch (err) {
      setError(apiErrorMessage(err, t('consentFailed')));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <p>
        {journal.blind_mode === 'DOUBLE_BLIND'
          ? t.rich('doubleBlind', { journal: journal.name, strong: (chunks) => <strong>{chunks}</strong> })
          : t.rich('singleBlind', { journal: journal.name, strong: (chunks) => <strong>{chunks}</strong> })}
      </p>

      <div>
        <h3 className="font-medium mb-2">{t('aiTitle')}</h3>
        <ul className="list-disc pl-5 space-y-1 text-sm">
          {journal.ai_policy.map((line) => <li key={line}>{line}</li>)}
        </ul>
      </div>

      {journal.author_consent_required && (
        <div className="notice notice-info">
          {draft.ai_consent_at ? (
            <p>{t('agreed')}</p>
          ) : (
            <div className="space-y-3">
              <p>{t('askConsent')}</p>
              <button type="button" className="btn-primary text-sm" onClick={agree} disabled={busy || locked}>
                {busy ? t('saving') : t('agree')}
              </button>
            </div>
          )}
        </div>
      )}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}

      {journal.license && (
        <p className="text-sm text-text-muted">
          {t.rich('license', {
            license: journal.license.name,
            link: (chunks) => (
              <a href={journal.license!.url} className="underline" target="_blank" rel="noreferrer">
                {chunks}
              </a>
            ),
          })}
        </p>
      )}
    </div>
  );
}
