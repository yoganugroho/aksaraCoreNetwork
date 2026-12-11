'use client';

/**
 * AI translation for one language (SPEC-publishing AI section; task PB8):
 * the label of a machine-translated text, "Translate with AI" and "Approve".
 * Nothing machine-translated is public or submitted until a person approves
 * it; the server checks the journal's AI policy on every run.
 */
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import { translationState } from '@/lib/publishing';

interface Props {
  languageName: string;
  text: { machine_translated?: boolean; approved_at?: string | null } | null | undefined;
  canTranslate: boolean;
  onTranslate: () => Promise<unknown>;
  onApprove: () => Promise<unknown>;
  onDone: () => void;
}

export default function TranslationBar({ languageName, text, canTranslate, onTranslate, onApprove, onDone }: Props) {
  const [busy, setBusy] = useState<'translate' | 'approve' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const t = useTranslations('translation');
  const state = translationState(text);
  const label = state === 'needs-approval' ? t('needsApproval') : state === 'approved' ? t('approved') : null;

  const act = async (which: 'translate' | 'approve', fn: () => Promise<unknown>, failure: string) => {
    setBusy(which);
    setError(null);
    try {
      await fn();
      onDone();
    } catch (err) {
      setError(apiErrorMessage(err, failure, t('notAllowed')));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex flex-wrap items-center gap-3 text-sm">
      {label && (
        <span className={state === 'needs-approval' ? 'font-medium text-warning' : 'text-text-muted'}>{label}</span>
      )}
      {state === 'needs-approval' && (
        <button type="button" className="btn-primary" disabled={!!busy}
          onClick={() => act('approve', onApprove, t('approveFailed'))}>
          {busy === 'approve' ? t('approving') : t('approve')}
        </button>
      )}
      {canTranslate && (
        <button type="button" className="btn-secondary" disabled={!!busy}
          onClick={() => act('translate', onTranslate, t('translateFailed'))}>
          {busy === 'translate' ? t('translating') : t('translate', { language: languageName })}
        </button>
      )}
      {error && <p role="alert" className="w-full text-danger">{error}</p>}
    </div>
  );
}
