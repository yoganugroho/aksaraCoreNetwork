'use client';

/**
 * The round's review copy (SPEC-files R4; SPEC-peer-review R1): its status,
 * the identity scan's report, a download to check it by eye and, in
 * double-blind, the confirmation that releases it to reviewers.
 */
import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import { type CopyFile, type Round, copyState, scanLines } from '@/lib/peer-review';
import { peerReviewApi } from '@/lib/peer-review-api';
import { filesApi } from '@/lib/submissions-api';

const TONES = { ok: 'notice-success', wait: 'notice-info', warn: 'notice-warning', danger: 'notice-danger' } as const;

interface Props {
  manuscriptId: string;
  round: Round;
  onConfirmed: () => void;
}

export default function ReviewCopyPanel({ manuscriptId, round, onConfirmed }: Props) {
  const t = useTranslations('peerReview.copy');
  const [file, setFile] = useState<CopyFile | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const state = copyState(round);
  const copyId = round.review_copy_file_id;

  useEffect(() => {
    if (!copyId) return;
    peerReviewApi.files(manuscriptId)
      .then((r) => setFile(r.data.find((f) => f.id === copyId) ?? null))
      .catch(() => setFile(null));
  }, [manuscriptId, copyId, round.review_copy_status, round.releasable]);

  const download = async () => {
    if (!copyId) return;
    try {
      const { data } = await filesApi.downloadLink(copyId);
      window.open(filesApi.absolute(data.url), '_blank', 'noopener');
    } catch (err) {
      setError(apiErrorMessage(err, t('downloadFailed')));
    }
  };

  const confirm = async () => {
    if (!copyId) return;
    setBusy(true);
    setError(null);
    try {
      await peerReviewApi.confirmCopy(copyId, acknowledged);
      onConfirmed();
    } catch (err) {
      setError(apiErrorMessage(err, t('confirmFailed')));
    } finally {
      setBusy(false);
    }
  };

  const lines = scanLines(file?.anon_report ?? null, t);
  const downloadable = round.review_copy_status !== 'PENDING' && round.review_copy_status !== 'FAILED';

  return (
    <section aria-labelledby="copy-heading" className="space-y-3">
      <h3 id="copy-heading" className="font-medium">{t('title')}</h3>
      <p className={`notice ${TONES[state.tone]} text-sm`}>{t(`states.${state.key}`)}</p>

      {lines.length > 0 && !round.releasable && (
        <div>
          <p className="label-base">{t('report')}</p>
          <ul className="list-disc pl-5 text-sm space-y-1">
            {lines.map((l) => <li key={l}>{l}</li>)}
          </ul>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        {copyId && downloadable && (
          <button type="button" className="btn-secondary" onClick={download}>{t('download')}</button>
        )}
        {state.confirmable && (
          <button type="button" className="btn-primary" onClick={confirm}
            disabled={busy || (state.warnings && !acknowledged)}>
            {busy ? t('confirming') : t('confirm')}
          </button>
        )}
      </div>
      {state.confirmable && state.warnings && (
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-1" checked={acknowledged} onChange={(e) => setAcknowledged(e.target.checked)} />
          {t('acknowledge')}
        </label>
      )}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </section>
  );
}
