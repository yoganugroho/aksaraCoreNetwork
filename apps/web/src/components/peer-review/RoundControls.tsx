'use client';

/**
 * Close or reopen a round (SPEC-peer-review R1). Closing moves the
 * manuscript to "awaiting decision", cancels open invitations and tells
 * reviewers still writing; with no review in yet it needs a reason.
 */
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { useConfirm } from '@/components/ConfirmDialog';
import { apiErrorMessage } from '@/lib/api';
import { type Round, canReopen, closeNeedsReason, isOpen } from '@/lib/peer-review';
import { peerReviewApi } from '@/lib/peer-review-api';
import { useDates } from '@/i18n/hooks';

interface Props {
  manuscriptId: string;
  rounds: readonly Round[];
  round: Round;
  onChange: () => void;
}

export default function RoundControls({ manuscriptId, rounds, round, onChange }: Props) {
  const t = useTranslations('peerReview');
  const confirm = useConfirm();
  const { day } = useDates();
  const [closing, setClosing] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const needsReason = closeNeedsReason(round);

  const run = async (call: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await call();
      setClosing(false);
      setReason('');
      onChange();
    } catch (err) {
      setError(apiErrorMessage(err, t('failed')));
    } finally {
      setBusy(false);
    }
  };

  if (!isOpen(round)) {
    return (
      <section className="space-y-2 text-sm">
        <p className="text-text-muted">
          {t('controls.closed', { date: day(round.closed_at) })}
          {round.close_reason && <> · {round.close_reason}</>}
        </p>
        {canReopen(rounds, round) && (
          <button type="button" className="btn-secondary" disabled={busy}
            onClick={async () => {
              if (await confirm({ title: t('controls.confirmReopen') })) run(() => peerReviewApi.reopen(manuscriptId, round.number));
            }}>
            {t('controls.reopen')}
          </button>
        )}
        {error && <p role="alert" className="text-danger">{error}</p>}
      </section>
    );
  }

  return (
    <section className="space-y-2">
      {!closing ? (
        <button type="button" className="btn-secondary" onClick={() => setClosing(true)}>{t('controls.close')}</button>
      ) : (
        <form className="space-y-3 rounded border border-border p-4 text-sm"
          onSubmit={(e) => { e.preventDefault(); run(() => peerReviewApi.close(manuscriptId, round.number, reason.trim() || null)); }}>
          <p>{t('controls.closeIntro')}</p>
          <div>
            <label htmlFor="close-reason" className="label-base">
              {needsReason ? t('controls.whyNoReview') : t('controls.note')}
            </label>
            <textarea id="close-reason" className="input-base w-full font-sans" rows={2} maxLength={2000}
              value={reason} onChange={(e) => setReason(e.target.value)} required={needsReason} />
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="submit" className="btn-primary" disabled={busy || (needsReason && !reason.trim())}>
              {busy ? t('controls.closing') : t('controls.close')}
            </button>
            <button type="button" className="btn-ghost" onClick={() => setClosing(false)}>{t('controls.keepOpen')}</button>
          </div>
        </form>
      )}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </section>
  );
}
