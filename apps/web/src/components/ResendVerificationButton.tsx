'use client';

import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { authApi } from '@/lib/api';

/** Asks for a new email verification link (SPEC-identity R3). */
export default function ResendVerificationButton({ className = 'btn-secondary' }: { className?: string }) {
  const t = useTranslations('auth');
  const [state, setState] = useState<'idle' | 'sending' | 'sent' | 'error'>('idle');
  const [error, setError] = useState('');

  const resend = async () => {
    setState('sending');
    try {
      await authApi.resendVerification();
      setState('sent');
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      setError(
        status === 429
          ? t('tooManyAttempts')
          : t('verify.resendFailed'),
      );
      setState('error');
    }
  };

  if (state === 'sent') {
    return (
      <p role="status" className="text-sm text-text">
        {t('verify.resent')}
      </p>
    );
  }

  return (
    <span className="inline-flex flex-wrap items-center gap-3">
      <button type="button" onClick={resend} disabled={state === 'sending'} className={className}>
        {state === 'sending' ? t('verify.resending') : t('verify.resend')}
      </button>
      {state === 'error' && (
        <span role="alert" className="text-sm text-danger">
          {error}
        </span>
      )}
    </span>
  );
}
