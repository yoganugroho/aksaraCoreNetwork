'use client';

/**
 * The emailed review invitation (SPEC-peer-review R2; task P9): the paper's
 * title and abstract, then accept or decline. Signed in, accepting links the
 * account. Signed out, the invitee signs in or creates an account with the
 * invited address, which the link has already proven (decision 2). The
 * token is read once, kept in sessionStorage for the sign-in round trip,
 * and dropped from the address bar.
 */
import { Suspense, useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useRouter, useSearchParams } from 'next/navigation';
import AuthShell from '@/components/AuthShell';
import { useAuth } from '@/contexts/AuthContext';
import { apiErrorMessage } from '@/lib/api';
import { type Invitation, invitationView } from '@/lib/reviewer';
import { reviewerApi } from '@/lib/reviewer-api';
import { forgetToken, readToken } from '@/lib/session-token';

const KEY = 'review-invitation-token';
const HERE = '/review-invitation';
type State = 'loading' | 'ready' | 'invalid' | 'error' | 'declined';

const status = (err: unknown) => (err as { response?: { status?: number } })?.response?.status;

function ReviewInvitation() {
  const params = useSearchParams();
  const router = useRouter();
  const t = useTranslations('reviews.invitation');
  const { user, isAuthenticated, login } = useAuth();
  const [token] = useState(() => readToken(KEY, params.get('token')));
  const [invitation, setInvitation] = useState<Invitation | null>(null);
  const [state, setState] = useState<State>(token ? 'loading' : 'invalid');
  const [mode, setMode] = useState<'choose' | 'register' | 'decline'>('choose');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [affiliation, setAffiliation] = useState('');
  const [reason, setReason] = useState('');
  const [alternate, setAlternate] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (window.location.search) window.history.replaceState(null, '', HERE);
    if (!token) return;
    reviewerApi
      .peek(token)
      .then((r) => {
        const view = invitationView(r.data);
        setInvitation(view);
        setFullName(view.invited_name);
        setState('ready');
      })
      .catch((err) => setState(status(err) === 400 ? 'invalid' : 'error'));
  }, [token]);

  const run = async (call: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await call();
    } catch (err) {
      if (status(err) === 400) setState('invalid');
      else setError(apiErrorMessage(err, t('failed')));
    } finally {
      setBusy(false);
    }
  };

  const accept = () => run(async () => {
    await reviewerApi.accept(token);
    forgetToken(KEY);
    router.push('/dashboard/reviews');
  });

  const register = () => run(async () => {
    if (!invitation) return;
    await reviewerApi.register(token, { full_name: fullName.trim(), password, affiliation: affiliation.trim() || null });
    forgetToken(KEY);
    await login(invitation.invited_email, password);
    router.push('/dashboard/reviews');
  });

  const decline = () => run(async () => {
    await reviewerApi.decline(token, reason.trim() || null, alternate.trim() || null);
    forgetToken(KEY);
    setState('declined');
  });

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
  if (state === 'error' || !invitation) {
    return (
      <AuthShell title={t('errorTitle')}>
        <p className="text-sm text-text-muted">{t('error')}</p>
      </AuthShell>
    );
  }
  if (state === 'declined') {
    return (
      <AuthShell title={t('declinedTitle')}>
        <p role="status" className="text-sm">{t('declined')}</p>
      </AuthShell>
    );
  }

  const signedIn = isAuthenticated && user;

  return (
    <AuthShell title={t('ask')} subtitle={invitation.journal_name}>
      <div className="space-y-5 text-sm">
        <section className="space-y-2">
          <h2 className="font-display text-lg leading-snug">{invitation.title}</h2>
          <p className="whitespace-pre-line text-text-muted">{invitation.abstract}</p>
        </section>
        {invitation.editor_message && (
          <blockquote className="border-l-2 border-border pl-3 whitespace-pre-line">{invitation.editor_message}</blockquote>
        )}
        <p className="text-text-muted">{t('due', { days: invitation.review_days })}</p>

        {mode === 'decline' ? (
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); decline(); }}>
            <div>
              <label htmlFor="reason" className="label-base">{t('reason')}</label>
              <textarea id="reason" className="input-base w-full" rows={3} maxLength={2000} value={reason}
                onChange={(e) => setReason(e.target.value)} />
            </div>
            <div>
              <label htmlFor="alternate" className="label-base">{t('alternate')}</label>
              <input id="alternate" className="input-base w-full" maxLength={500} value={alternate}
                placeholder={t('alternatePlaceholder')} onChange={(e) => setAlternate(e.target.value)} />
            </div>
            <div className="flex gap-3">
              <button type="submit" className="btn-danger" disabled={busy}>{busy ? t('sending') : t('decline')}</button>
              <button type="button" className="btn-ghost" onClick={() => setMode('choose')} disabled={busy}>{t('back')}</button>
            </div>
          </form>
        ) : signedIn ? (
          <div className="space-y-3">
            {user.is_verified ? (
              <p className="text-text-muted">{t('signedInAs', { email: user.email })}</p>
            ) : (
              <p className="notice notice-warning">{t('verifyFirst')}</p>
            )}
            <div className="flex flex-wrap gap-3">
              <button type="button" className="btn-primary" onClick={accept} disabled={busy || !user.is_verified}>
                {busy ? t('accepting') : t('accept')}
              </button>
              <button type="button" className="btn-secondary" onClick={() => setMode('decline')} disabled={busy}>{t('decline')}</button>
            </div>
          </div>
        ) : mode === 'register' ? (
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); register(); }}>
            <div>
              <label htmlFor="email" className="label-base">{t('email')}</label>
              <input id="email" className="input-base w-full" value={invitation.invited_email} readOnly aria-readonly="true" />
              <p className="text-xs text-text-muted mt-1">{t('emailHelp')}</p>
            </div>
            <div>
              <label htmlFor="full-name" className="label-base">{t('fullName')}</label>
              <input id="full-name" className="input-base w-full" required maxLength={255} autoComplete="name"
                value={fullName} onChange={(e) => setFullName(e.target.value)} />
            </div>
            <div>
              <label htmlFor="password" className="label-base">{t('password')}</label>
              <input id="password" type="password" className="input-base w-full" required minLength={8} maxLength={128}
                autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </div>
            <div>
              <label htmlFor="affiliation" className="label-base">{t('affiliation')}</label>
              <input id="affiliation" className="input-base w-full" maxLength={500} autoComplete="organization"
                value={affiliation} onChange={(e) => setAffiliation(e.target.value)} />
            </div>
            <div className="flex gap-3">
              <button type="submit" className="btn-primary" disabled={busy || !fullName.trim() || password.length < 8}>
                {busy ? t('creating') : t('createAndAccept')}
              </button>
              <button type="button" className="btn-ghost" onClick={() => setMode('choose')} disabled={busy}>{t('back')}</button>
            </div>
          </form>
        ) : (
          <div className="space-y-3">
            <p className="text-text-muted">{t('chooseIntro')}</p>
            <div className="flex flex-wrap gap-3">
              <Link href={`/login?next=${HERE}`} className="btn-primary">{t('signInAndAccept')}</Link>
              <button type="button" className="btn-secondary" onClick={() => setMode('register')}>{t('createAccount')}</button>
              <button type="button" className="btn-ghost" onClick={() => setMode('decline')}>{t('decline')}</button>
            </div>
          </div>
        )}
        {error && <p role="alert" className="text-danger">{error}</p>}
      </div>
    </AuthShell>
  );
}

export default function ReviewInvitationPage() {
  return (
    <Suspense fallback={null}>
      <ReviewInvitation />
    </Suspense>
  );
}
