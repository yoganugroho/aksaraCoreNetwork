'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import AuthShell from '@/components/AuthShell';
import { apiErrorMessage, authApi } from '@/lib/api';

export default function ForgotPasswordPage() {
  const t = useTranslations('auth');
  const [email, setEmail] = useState('');
  const [sentMessage, setSentMessage] = useState('');
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setIsLoading(true);
    try {
      const { data } = await authApi.requestPasswordReset(email);
      setSentMessage(data.message);
    } catch (err) {
      const tooMany = (err as { response?: { status?: number } })?.response?.status === 429;
      setError(
        tooMany
          ? t('forgot.tooMany')
          : apiErrorMessage(err, t('failed')),
      );
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <AuthShell title={t('forgot.title')} subtitle={t('forgot.subtitle')}>
      {sentMessage ? (
        <div className="space-y-5">
          <p role="status" className="text-sm leading-relaxed text-text">
            {t('forgot.sent', { message: sentMessage })}
          </p>
          <Link href="/login" className="btn-primary w-full">{t('forgot.back')}</Link>
        </div>
      ) : (
        <form onSubmit={handleSubmit} id="forgot-password-form" className="space-y-4">
          <div>
            <label htmlFor="email" className="label-base">{t('email')}</label>
            <input
              id="email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              autoComplete="email"
              placeholder={t('emailPlaceholder')}
              className="input-base"
            />
          </div>

          {error && (
            <div role="alert" className="notice notice-danger">{error}</div>
          )}

          <button type="submit" disabled={isLoading} className="btn-primary w-full">
            {isLoading ? t('forgot.submitting') : t('forgot.submit')}
          </button>
        </form>
      )}

      <p className="mt-6 text-sm text-text-muted">
        {t.rich('forgot.remembered', { link: (chunks) => <Link href="/login" className="link">{chunks}</Link> })}
      </p>
    </AuthShell>
  );
}
