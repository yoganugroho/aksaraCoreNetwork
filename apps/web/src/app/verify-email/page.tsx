'use client';

import { Suspense, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { useTranslations } from 'next-intl';
import AuthShell from '@/components/AuthShell';
import ResendVerificationButton from '@/components/ResendVerificationButton';
import { useAuth } from '@/contexts/AuthContext';
import { authApi } from '@/lib/api';

function VerifyEmail() {
  const params = useSearchParams();
  const { user, isAuthenticated, refresh } = useAuth();
  const t = useTranslations('auth');
  // Read the token once, then drop it from the address bar so it doesn't
  // stay in history (SPEC-identity R3, as for password reset).
  const [token] = useState(() => params.get('token') ?? '');
  const [state, setState] = useState<'verifying' | 'done' | 'invalid' | 'error'>(
    token ? 'verifying' : 'invalid',
  );
  // The link works once: in development React runs effects twice, and a
  // second POST would turn a success into "invalid".
  const sent = useRef(false);

  useEffect(() => {
    if (window.location.search) window.history.replaceState(null, '', '/verify-email');
    if (!token || sent.current) return;
    sent.current = true;
    authApi
      .verifyEmail(token)
      .then(async () => {
        setState('done');
        await refresh(); // the dashboard banner goes away
      })
      .catch((err) => {
        const status = (err as { response?: { status?: number } })?.response?.status;
        setState(status === 400 ? 'invalid' : 'error');
      });
  }, [token, refresh]);

  if (state === 'verifying') {
    return <p role="status" className="text-sm text-text-muted">{t('verify.verifying')}</p>;
  }

  if (state === 'done') {
    return (
      <div className="space-y-5">
        <p role="status" className="text-sm leading-relaxed text-text">
          {t('verify.done')}
        </p>
        <Link href={isAuthenticated ? '/dashboard' : '/login'} className="btn-primary w-full">
          {isAuthenticated ? t('verify.toDashboard') : t('signIn')}
        </Link>
      </div>
    );
  }

  if (state === 'error') {
    return (
      <p role="alert" className="text-sm leading-relaxed text-text">
        {t('verify.error')}
      </p>
    );
  }

  return (
    <div className="space-y-5">
      <p role="alert" className="text-sm leading-relaxed text-text">
        {t('verify.invalid')}
      </p>
      {user?.is_verified ? (
        <Link href="/dashboard" className="btn-primary w-full">
          {t('verify.alreadyConfirmed')}
        </Link>
      ) : isAuthenticated ? (
        <ResendVerificationButton className="btn-primary" />
      ) : (
        <Link href="/login" className="btn-primary w-full">
          {t('verify.signInForLink')}
        </Link>
      )}
    </div>
  );
}

export default function VerifyEmailPage() {
  const t = useTranslations('auth');
  return (
    <AuthShell title={t('verify.title')}>
      <Suspense fallback={null}>
        <VerifyEmail />
      </Suspense>
    </AuthShell>
  );
}
