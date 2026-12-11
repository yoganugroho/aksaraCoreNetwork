'use client';

/**
 * A co-author confirms or declines from the emailed link (SPEC-submissions
 * R5, task S11). Works signed out; signing in first links the confirmation
 * to the account. The token is read once, kept in sessionStorage for the
 * sign-in round trip, and dropped from the address bar.
 */
import { Suspense, useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useSearchParams } from 'next/navigation';
import AuthShell from '@/components/AuthShell';
import { useAuth } from '@/contexts/AuthContext';
import { submissionsApi } from '@/lib/submissions-api';
import { forgetToken, readToken } from '@/lib/session-token';

const KEY = 'coauthor-confirmation-token';
type Request = { contributor_name: string; title: string; journal_name: string; submitter_name: string };
type State = 'loading' | 'ready' | 'invalid' | 'error' | 'confirmed' | 'submitted' | 'declined';

function ConfirmAuthorship() {
  const params = useSearchParams();
  const t = useTranslations('confirmAuthorship');
  const { user, isAuthenticated } = useAuth();
  const [token] = useState(() => readToken(KEY, params.get('token')));
  const [request, setRequest] = useState<Request | null>(null);
  const [state, setState] = useState<State>(token ? 'loading' : 'invalid');
  const [declining, setDeclining] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (window.location.search) window.history.replaceState(null, '', '/confirm-authorship');
    if (!token) return;
    submissionsApi
      .peekAuthorship(token)
      .then((r) => { setRequest(r.data); setState('ready'); })
      .catch((err) => {
        const status = (err as { response?: { status?: number } })?.response?.status;
        setState(status === 400 ? 'invalid' : 'error');
      });
  }, [token]);

  const answer = async (confirm: boolean) => {
    setBusy(true);
    try {
      if (confirm) {
        const { data } = await submissionsApi.confirmAuthorship(token);
        setState(data.submitted ? 'submitted' : 'confirmed');
      } else {
        await submissionsApi.declineAuthorship(token, reason.trim() || null);
        setState('declined');
      }
      forgetToken(KEY);
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      setState(status === 400 ? 'invalid' : 'error');
    } finally {
      setBusy(false);
    }
  };

  if (state === 'loading') {
    return <AuthShell title={t('title')}><p aria-busy="true" className="text-text-muted">{t('checking')}</p></AuthShell>;
  }
  if (state === 'invalid') {
    return (
      <AuthShell title={t('invalidTitle')}>
        <p className="text-sm text-text-muted">{t('invalid')}</p>
      </AuthShell>
    );
  }
  if (state === 'error') {
    return (
      <AuthShell title={t('errorTitle')}>
        <p className="text-sm text-text-muted">{t('error')}</p>
      </AuthShell>
    );
  }
  if (state === 'confirmed' || state === 'submitted' || state === 'declined') {
    return (
      <AuthShell title={state === 'declined' ? t('thanks') : t('confirmedTitle')}>
        <p role="status" className="text-sm">
          {state === 'declined' && t('declined')}
          {state === 'confirmed' && t('confirmed')}
          {state === 'submitted' && t('submitted', { journal: request?.journal_name ?? '' })}
        </p>
      </AuthShell>
    );
  }

  return (
    <AuthShell title={t('ask')} subtitle={request?.journal_name}>
      <div className="space-y-4 text-sm">
        <p>
          {t.rich('request', {
            submitter: request?.submitter_name ?? '',
            title: request?.title ?? '',
            journal: request?.journal_name ?? '',
            contributor: request?.contributor_name ?? '',
            strong: (c) => <strong>{c}</strong>,
          })}
        </p>
        {isAuthenticated && user?.is_verified ? (
          <p className="text-text-muted">{t('signedIn', { email: user.email })}</p>
        ) : (
          <p className="text-text-muted">
            {t.rich('signInFirst', { link: (c) => <Link href="/login?next=/confirm-authorship" className="underline">{c}</Link> })}
          </p>
        )}

        {declining ? (
          <div className="space-y-3">
            <label htmlFor="reason" className="label-base">{t('reason')}</label>
            <textarea id="reason" className="input-base w-full" rows={3} value={reason} maxLength={2000}
              onChange={(e) => setReason(e.target.value)} />
            <div className="flex gap-3">
              <button type="button" className="btn-danger" onClick={() => answer(false)} disabled={busy}>
                {busy ? t('sending') : t('decline')}
              </button>
              <button type="button" className="btn-ghost" onClick={() => setDeclining(false)} disabled={busy}>{t('back')}</button>
            </div>
          </div>
        ) : (
          <div className="flex gap-3">
            <button type="button" className="btn-primary" onClick={() => answer(true)} disabled={busy}>
              {busy ? t('confirming') : t('yes')}
            </button>
            <button type="button" className="btn-secondary" onClick={() => setDeclining(true)} disabled={busy}>
              {t('no')}
            </button>
          </div>
        )}
      </div>
    </AuthShell>
  );
}

export default function ConfirmAuthorshipPage() {
  return (
    <Suspense fallback={null}>
      <ConfirmAuthorship />
    </Suspense>
  );
}
