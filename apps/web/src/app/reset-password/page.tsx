'use client';

import { Suspense, useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useTranslations } from 'next-intl';
import AuthShell from '@/components/AuthShell';
import { apiErrorMessage, authApi } from '@/lib/api';

function ResetPasswordForm() {
  const router = useRouter();
  const t = useTranslations('auth');
  const params = useSearchParams();
  // Read the token once, then drop it from the address bar so it doesn't
  // stay in history (SPEC-identity R2).
  const [token] = useState(() => params.get('token') ?? '');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState('');
  const [linkInvalid, setLinkInvalid] = useState(false);
  const [isLoading, setIsLoading] = useState(false);

  useEffect(() => {
    if (window.location.search) window.history.replaceState(null, '', '/reset-password');
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    if (password !== confirm) {
      setError(t('reset.mismatch'));
      return;
    }
    setIsLoading(true);
    try {
      await authApi.confirmPasswordReset(token, password);
      router.push('/login?reset=1');
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 400) setLinkInvalid(true);
      else if (status === 422) setError(t('reset.rules'));
      else if (status === 429) setError(t('tooManyAttempts'));
      else setError(apiErrorMessage(err, t('failed')));
    } finally {
      setIsLoading(false);
    }
  };

  if (!token || linkInvalid) {
    return (
      <div className="space-y-5">
        <p role="alert" className="text-sm leading-relaxed text-text">
          {t('reset.invalidLink')}
        </p>
        <Link href="/forgot-password" className="btn-primary w-full">
          {t('reset.newLink')}
        </Link>
      </div>
    );
  }

  return (
    <form onSubmit={handleSubmit} id="reset-password-form" className="space-y-4">
      {[
        { id: 'new-password', label: t('reset.newPassword'), value: password, set: setPassword },
        { id: 'confirm-password', label: t('reset.repeat'), value: confirm, set: setConfirm },
      ].map((f) => (
        <div key={f.id}>
          <label htmlFor={f.id} className="label-base">{f.label}</label>
          <input
            id={f.id}
            type="password"
            value={f.value}
            onChange={(e) => f.set(e.target.value)}
            required
            minLength={8}
            maxLength={128}
            autoComplete="new-password"
            className="input-base"
          />
        </div>
      ))}
      <p className="text-xs text-text-muted">
        {t('reset.hint')}
      </p>

      {error && (
        <div role="alert" className="notice notice-danger">
          {error}
        </div>
      )}

      <button type="submit" disabled={isLoading} className="btn-primary w-full">
        {isLoading ? t('reset.submitting') : t('reset.submit')}
      </button>
    </form>
  );
}

export default function ResetPasswordPage() {
  const t = useTranslations('auth');
  return (
    <AuthShell title={t('reset.title')}>
      <Suspense fallback={null}>
        <ResetPasswordForm />
      </Suspense>
    </AuthShell>
  );
}
