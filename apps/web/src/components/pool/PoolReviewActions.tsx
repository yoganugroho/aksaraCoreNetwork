'use client';

/**
 * A pool reviewer's submitted review (tasks/pool-connector PC10, SPEC-pool-connector
 * R5): approve for payment (an optional 1–5 rating), ask for one revision (a
 * reason the reviewer sees), and after that revision reject the replacement.
 * Each is one call to ARN; ARN refuses a repeat and its message is shown.
 */
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { useConfirm } from '@/components/ConfirmDialog';

import { apiErrorMessage } from '@/lib/api';
import { poolReviewActions, type PoolReviewAction } from '@/lib/pool';
import { poolApi } from '@/lib/pool-api';
import type { Assignment } from '@/lib/peer-review';

export default function PoolReviewActions({ assignment, onChange }: { assignment: Assignment; onChange: () => void }) {
  const t = useTranslations('pool.review');
  const confirm = useConfirm();
  const [open, setOpen] = useState<PoolReviewAction | null>(null);
  const [rating, setRating] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<PoolReviewAction | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (!assignment.pool_job_id) return null;
  const actions = poolReviewActions(assignment);
  // A free job (diamond OA) pays nothing, so its copy says nothing about money
  const free = Boolean(assignment.pool_job_free);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!open) return;
    if (open !== 'approve' && !reason.trim()) {
      setError(t('needReason'));
      return;
    }
    if (open === 'reject' && !(await confirm({ title: free ? t('free.confirmReject') : t('confirmReject'), danger: true }))) return;
    setBusy(true);
    setError(null);
    try {
      if (open === 'approve') await poolApi.approve(assignment.id, rating ? Number(rating) : null);
      else if (open === 'revision') await poolApi.revision(assignment.id, reason.trim());
      else await poolApi.reject(assignment.id, reason.trim());
      setDone(open);
      setOpen(null);
      setReason('');
      setRating('');
      onChange();
    } catch (err) {
      setError(apiErrorMessage(err, t('failed')));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-2">
      <p className="text-text-muted">
        <span className="badge badge-info">{t('fromPool')}</span>
        {assignment.revision_reason && <> {t('revisionAsked', { reason: assignment.revision_reason })}</>}
      </p>
      {done && <p className="text-success">{free && done !== 'revision' ? t(`free.done.${done}`) : t(`done.${done}`)}</p>}

      {open ? (
        <form onSubmit={submit} className="space-y-2">
          {open === 'approve' ? (
            <div>
              <label htmlFor={`rating-${assignment.id}`} className="label-base">{t('rating')}</label>
              <select id={`rating-${assignment.id}`} className="input-base" value={rating} onChange={(e) => setRating(e.target.value)}>
                <option value="">{t('noRating')}</option>
                {[5, 4, 3, 2, 1].map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
            </div>
          ) : (
            <div>
              <label htmlFor={`reason-${assignment.id}`} className="label-base">
                {open === 'revision' ? t('revisionReason') : t('rejectReason')}
              </label>
              <textarea id={`reason-${assignment.id}`} className="input-base w-full" rows={3} maxLength={2000}
                value={reason} onChange={(e) => setReason(e.target.value)} />
              {open === 'revision' && <p className="text-xs text-text-subtle mt-1">{t('revisionHint')}</p>}
            </div>
          )}
          <div className="flex flex-wrap gap-2">
            <button type="submit" className={open === 'reject' ? 'btn-danger' : 'btn-primary'} disabled={busy}>
              {t(`submit.${open}`)}
            </button>
            <button type="button" className="btn-ghost" onClick={() => setOpen(null)}>{t('cancel')}</button>
          </div>
        </form>
      ) : (
        actions.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {actions.map((action) => (
              <button key={action} type="button" className={action === 'reject' ? 'btn-ghost' : 'btn-secondary'}
                onClick={() => { setOpen(action); setError(null); setDone(null); }}>
                {free && action === 'approve' ? t('free.actions.approve') : t(`actions.${action}`)}
              </button>
            ))}
          </div>
        )
      )}
      {error && <p role="alert" className="text-danger">{error}</p>}
    </div>
  );
}
