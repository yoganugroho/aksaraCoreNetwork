'use client';

/**
 * Invite a reviewer by email (SPEC-peer-review R2). The author's suggested
 * reviewers fill the form in one click. When the API warns (the authors
 * excluded this person, or they declined before), the editor reads the
 * warning and invites anyway or not.
 */
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import { type Assignment, inviteWarnings, suggestionGroups } from '@/lib/peer-review';
import { peerReviewApi } from '@/lib/peer-review-api';
import type { ReviewerSuggestion } from '@/lib/submissions';

interface Props {
  manuscriptId: string;
  roundNumber: number;
  /** Invitations can go out (double-blind: the copy is confirmed). */
  ready: boolean;
  suggestions: readonly ReviewerSuggestion[];
  assignments: readonly Assignment[];
  onInvited: () => void;
}

export default function InviteForm({ manuscriptId, roundNumber, ready, suggestions, assignments, onInvited }: Props) {
  const t = useTranslations('peerReview');
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const [message, setMessage] = useState('');
  const [warnings, setWarnings] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const groups = suggestionGroups(suggestions, assignments);

  const fill = (s: ReviewerSuggestion) => {
    setName(s.name);
    setEmail(s.email ?? '');
    setWarnings(null);
    setError(null);
  };

  const send = async (confirm: boolean) => {
    setBusy(true);
    setError(null);
    try {
      await peerReviewApi.invite(manuscriptId, roundNumber, {
        email: email.trim(),
        name: name.trim(),
        message: message.trim() || null,
        confirm,
      });
      setEmail('');
      setName('');
      setMessage('');
      setWarnings(null);
      onInvited();
    } catch (err) {
      const w = inviteWarnings(err);
      if (w) setWarnings(w);
      else setError(apiErrorMessage(err, t('invite.failed')));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="invite-heading" className="space-y-4">
      <h3 id="invite-heading" className="font-medium">{t('invite.title')}</h3>

      {(groups.suggested.length > 0 || groups.excluded.length > 0) && (
        <div className="grid gap-4 sm:grid-cols-2 text-sm">
          <div>
            <p className="label-base">{t('invite.suggested')}</p>
            {groups.suggested.length === 0 && <p className="text-text-muted">{t('none')}</p>}
            <ul className="space-y-2">
              {groups.suggested.map((s) => (
                <li key={`${s.name}-${s.email}`}>
                  <button type="button" className="link text-left" onClick={() => fill(s)} disabled={!ready}>
                    {s.name}
                  </button>
                  {s.invited && <span className="badge badge-info ml-2">{t('invite.invited')}</span>}
                  {s.email && <span className="block text-text-muted">{s.email}</span>}
                  {s.reason && <span className="block text-text-muted">{s.reason}</span>}
                </li>
              ))}
            </ul>
          </div>
          <div>
            <p className="label-base">{t('invite.excluded')}</p>
            {groups.excluded.length === 0 && <p className="text-text-muted">{t('none')}</p>}
            <ul className="space-y-2">
              {groups.excluded.map((s) => (
                <li key={`${s.name}-${s.email}`}>
                  <span className="font-medium">{s.name}</span>
                  {s.email && <span className="block text-text-muted">{s.email}</span>}
                  {s.reason && <span className="block text-text-muted">{s.reason}</span>}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {!ready ? (
        <p className="text-sm text-text-muted">{t('invite.notReady')}</p>
      ) : (
        <form className="space-y-3 rounded border border-border p-4"
          onSubmit={(e) => { e.preventDefault(); send(false); }}>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="invite-name" className="label-base">{t('invite.name')}</label>
              <input id="invite-name" className="input-base w-full" value={name} required maxLength={300}
                onChange={(e) => { setName(e.target.value); setWarnings(null); }} />
            </div>
            <div>
              <label htmlFor="invite-email" className="label-base">{t('invite.email')}</label>
              <input id="invite-email" type="email" className="input-base w-full" value={email} required
                onChange={(e) => { setEmail(e.target.value); setWarnings(null); }} />
            </div>
          </div>
          <div>
            <label htmlFor="invite-message" className="label-base">{t('invite.note')}</label>
            <textarea id="invite-message" className="input-base w-full font-sans" rows={3} maxLength={2000}
              value={message} onChange={(e) => setMessage(e.target.value)} />
            <p className="text-xs text-text-muted mt-1">{t('invite.noteHelp')}</p>
          </div>

          {warnings ? (
            <div role="alert" className="notice notice-warning text-sm space-y-2">
              {warnings.map((w) => <p key={w}>{w}</p>)}
              <div className="flex flex-wrap gap-2">
                <button type="button" className="btn-primary" onClick={() => send(true)} disabled={busy}>
                  {t('invite.anyway')}
                </button>
                <button type="button" className="btn-ghost" onClick={() => setWarnings(null)}>{t('invite.dont')}</button>
              </div>
            </div>
          ) : (
            <button type="submit" className="btn-primary" disabled={busy || !email.trim() || !name.trim()}>
              {busy ? t('invite.sending') : t('invite.send')}
            </button>
          )}
          {error && <p role="alert" className="text-sm text-danger">{error}</p>}
        </form>
      )}
    </section>
  );
}
