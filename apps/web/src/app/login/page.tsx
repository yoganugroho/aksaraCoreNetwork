'use client';

import { Suspense, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { useAuth } from '@/contexts/AuthContext';
import AuthShell from '@/components/AuthShell';
import DemoRoles from '@/components/demo/DemoRoles';
import { useDemoStatus } from '@/components/demo/useDemoStatus';
import { safeNext } from '@/lib/submissions';

// Shown after /reset-password or /register sends the user here.
function LoginNotice() {
  const params = useSearchParams();
  const t = useTranslations();
  if (params.get('registered') === '1') {
    return (
      <div role="status" className="notice notice-success mb-5">
        {t('auth.login.registered')}
      </div>
    );
  }
  if (params.get('reset') !== '1') return null;
  return (
    <div role="status" className="notice notice-success mb-5">
      {t('auth.login.passwordChanged')}
    </div>
  );
}

export default function LoginPage() {
  const router = useRouter();
  const { login } = useAuth();
  const t = useTranslations('auth');
  const td = useTranslations('demo');
  const demo = useDemoStatus();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setIsLoading(true);
    try {
      await login(email, password);
      // ?next= brings the user back, e.g. to an emailed co-author link (relative paths only)
      router.push(safeNext(new URLSearchParams(window.location.search).get('next')) ?? '/dashboard');
    } catch (err: unknown) {
      const response = (err as {
        response?: { status?: number; data?: { detail?: { detail?: string } | string } };
      })?.response;
      const msg = response?.data?.detail;
      // No response (network/CORS, e.g. a proxy 502 without CORS headers) or a
      // server error: the credentials were never checked, so don't blame them.
      if (!response || (response.status ?? 0) >= 500) {
        setError(t('unreachable'));
      } else if (typeof msg === 'object' && msg?.detail) {
        setError(msg.detail);
      } else if (typeof msg === 'string') {
        setError(msg);
      } else {
        setError(t('login.invalid'));
      }
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <AuthShell title={t('login.title')}>
      <Suspense fallback={null}>
        <LoginNotice />
      </Suspense>
      <form onSubmit={handleSubmit} id="login-form" className="space-y-4">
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

        <div>
          <div className="flex items-baseline justify-between">
            <label htmlFor="password" className="label-base">{t('password')}</label>
            <Link href="/forgot-password" className="link text-sm">{t('login.forgot')}</Link>
          </div>
          <input
            id="password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            autoComplete="current-password"
            className="input-base"
          />
        </div>

        {error && (
          <div role="alert" className="notice notice-danger">{error}</div>
        )}

        <button id="login-submit" type="submit" disabled={isLoading} className="btn-primary w-full">
          {isLoading ? t('login.submitting') : t('signIn')}
        </button>
      </form>

      {demo.enabled ? (
        // Registration is off on a demo instance; the sample accounts take its place
        <section aria-labelledby="demo-heading" className="mt-6 border-t border-border pt-6">
          <h2 id="demo-heading" className="text-sm font-medium text-text">{td('loginTitle')}</h2>
          <p className="mt-1 text-sm text-text-muted">{td('loginHelp')}</p>
          <div className="mt-4">
            <DemoRoles accounts={demo.accounts} variant="list" />
          </div>
        </section>
      ) : (
        <p className="mt-6 text-sm text-text-muted">
          {t.rich('login.noAccount', { link: (chunks) => <Link href="/register" className="link">{chunks}</Link> })}
        </p>
      )}
    </AuthShell>
  );
}
