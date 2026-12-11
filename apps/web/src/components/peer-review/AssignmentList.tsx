'use client';

/**
 * The round's invitations with their status and due date (SPEC-peer-review
 * R2, R3), and what the editor can do with each: resend or cancel an
 * invitation, extend or cancel a review in progress.
 */
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { useConfirm } from '@/components/ConfirmDialog';
import { apiErrorMessage } from '@/lib/api';
import {
  type Assignment,
  type AssignmentAction,
  assignmentActions,
  dueAtFromDate,
  extendDefault,
} from '@/lib/peer-review';
import { peerReviewApi } from '@/lib/peer-review-api';
import { useDates } from '@/i18n/hooks';
import PoolReviewActions from '@/components/pool/PoolReviewActions';

const BADGES: Readonly<Record<string, string>> = {
  INVITED: 'badge-info',
  ACCEPTED: 'badge-warning',
  SUBMITTED: 'badge-success',
  DECLINED: 'badge-neutral',
  CANCELLED: 'badge-neutral',
  EXPIRED: 'badge-danger',
};

interface Props {
  assignments: readonly Assignment[];
  roundOpen: boolean;
  onChange: () => void;
}

export default function AssignmentList({ assignments, roundOpen, onChange }: Props) {
  const { day } = useDates();
  const t = useTranslations('peerReview');
  const confirm = useConfirm();
  const [extending, setExtending] = useState<{ id: string; date: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const act = async (a: Assignment, action: AssignmentAction) => {
    if (action === 'extend') {
      setExtending({ id: a.id, date: extendDefault(a.due_at) });
      return;
    }
    const ask = action === 'cancel'
      ? a.status === 'ACCEPTED'
        ? t('assignments.confirmCancelReview', { name: a.invited_name })
        : t('assignments.confirmCancelInvitation', { name: a.invited_name })
      : t('assignments.confirmResend', { name: a.invited_name });
    if (!(await confirm({ title: ask, danger: action === 'cancel' }))) return;
    await run(a.id, () => (action === 'cancel' ? peerReviewApi.cancel(a.id) : peerReviewApi.resend(a.id)));
  };

  const run = async (id: string, call: () => Promise<unknown>) => {
    setBusy(id);
    setError(null);
    try {
      await call();
      setExtending(null);
      onChange();
    } catch (err) {
      setError(apiErrorMessage(err, t('failed')));
    } finally {
      setBusy(null);
    }
  };

  if (assignments.length === 0) {
    return <p className="text-sm text-text-muted">{t('assignments.noneYet')}</p>;
  }

  return (
    <div className="space-y-2">
      <ul className="divide-y divide-border rounded border border-border">
        {assignments.map((a) => (
          <li key={a.id} className="p-3 space-y-2 text-sm">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <div>
                <span className="font-medium">{a.invited_name}</span>
                {a.alias && <span className="text-text-muted"> · {a.alias}</span>}
                <span className="block text-text-muted">{a.invited_email}</span>
              </div>
              <span className={`badge ${BADGES[a.status] ?? 'badge-neutral'}`}>{t.has(`status.${a.status}`) ? t(`status.${a.status}`) : a.status}</span>
            </div>
            <p className="text-text-muted">
              {t('assignments.invited', { date: day(a.invited_at) })}
              {a.due_at && t('assignments.due', { date: day(a.due_at) })}
              {a.reminders_sent > 0 && t('assignments.reminders', { count: a.reminders_sent })}
            </p>
            {a.status === 'DECLINED' && (a.decline_reason || a.suggested_alternate) && (
              <p className="text-text-muted">
                {a.decline_reason && t('assignments.reason', { reason: a.decline_reason })}
                {a.suggested_alternate && t('assignments.suggests', { name: a.suggested_alternate })}
              </p>
            )}

            <PoolReviewActions assignment={a} onChange={onChange} />

            {extending?.id === a.id ? (
              <form className="flex flex-wrap items-end gap-2"
                onSubmit={(e) => { e.preventDefault(); run(a.id, () => peerReviewApi.extend(a.id, dueAtFromDate(extending.date))); }}>
                <div>
                  <label htmlFor={`due-${a.id}`} className="label-base">{t('assignments.newDue')}</label>
                  <input id={`due-${a.id}`} type="date" className="input-base" value={extending.date}
                    min={new Date().toISOString().slice(0, 10)}
                    onChange={(e) => setExtending({ id: a.id, date: e.target.value })} required />
                </div>
                <button type="submit" className="btn-primary" disabled={busy === a.id}>{t('assignments.extend')}</button>
                <button type="button" className="btn-ghost" onClick={() => setExtending(null)}>{t('cancel')}</button>
              </form>
            ) : (
              assignmentActions(a, roundOpen).length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {assignmentActions(a, roundOpen).map((action) => (
                    <button key={action} type="button" disabled={busy === a.id}
                      className={action === 'cancel' ? 'btn-ghost' : 'btn-secondary'}
                      onClick={() => act(a, action)}>
                      {t(`assignments.actions.${action}`)}
                    </button>
                  ))}
                </div>
              )
            )}
          </li>
        ))}
      </ul>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </div>
  );
}
