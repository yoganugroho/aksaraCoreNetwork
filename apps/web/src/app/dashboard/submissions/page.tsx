'use client';

/** My submissions (SPEC-submissions R9, task S11): every journal manuscript I submitted or co-wrote. */
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useDates, useStateLabel } from '@/i18n/hooks';
import PageHeader from '@/components/PageHeader';
import { apiErrorMessage } from '@/lib/api';
import { authorHref, canWithdraw, stateTone, type SubmissionRow } from '@/lib/submissions';
import { submissionsApi } from '@/lib/submissions-api';

export default function MySubmissionsPage() {
  const t = useTranslations('submissions.mine');
  const { day } = useDates();
  const stateLabel = useStateLabel();
  const [rows, setRows] = useState<SubmissionRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setRows((await submissionsApi.mine()).data);
    } catch (err) {
      setError(apiErrorMessage(err, t('loadFailed')));
    }
  }, [t]);

  useEffect(() => { load(); }, [load]);

  const withdraw = async (id: string) => {
    setBusy(true);
    setError(null);
    try {
      await submissionsApi.withdraw(id, reason.trim());
      setConfirming(null);
      setReason('');
      await load();
    } catch (err) {
      setError(apiErrorMessage(err, t('withdrawFailed')));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page">
      <PageHeader
        className="mb-6"
        eyebrow={t('eyebrow')}
        title={t('title')}
        description={t('description')}
        actions={<Link href="/dashboard/submit" className="btn-secondary text-sm">{t('submit')}</Link>}
      />
      {error && <p role="alert" className="notice notice-danger mb-4">{error}</p>}
      {!rows && !error && <p aria-busy="true" className="text-text-muted">{t('loading')}</p>}
      {rows && rows.length === 0 && (
        <p className="text-text-muted">{t('empty')}</p>
      )}
      {rows && rows.length > 0 && (
        <ul className="stagger-children space-y-3">
          {rows.map((r) => (
            <li key={r.id} className="card p-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <Link href={authorHref(r)} className="font-medium hover:underline">
                    {r.title || <em>{t('untitled')}</em>}
                  </Link>
                  <p className="text-sm text-text-muted">
                    {r.journal_name}
                    {r.display_number && <> · <span className="font-mono">{r.display_number}</span></>}
                    {r.version_number > 1 && t('version', { number: r.version_number })}
                    {' · '}{t('lastChange', { date: day(r.updated_at) })}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <span className={`badge badge-${stateTone(r.editorial_state)}`}>{stateLabel(r.editorial_state)}</span>
                  {canWithdraw(r.editorial_state) && confirming !== r.id && (
                    <button type="button" className="btn-ghost text-sm" onClick={() => { setConfirming(r.id); setReason(''); }}>
                      {t.rich('withdraw', { title: r.title ?? '', hidden: (chunks) => <span className="sr-only">{chunks}</span> })}
                    </button>
                  )}
                </div>
              </div>
              {confirming === r.id && (
                <div className="mt-3 space-y-2">
                  <label htmlFor={`reason-${r.id}`} className="label-base">
                    {t('reason')}
                  </label>
                  <textarea id={`reason-${r.id}`} className="input-base w-full" rows={2} maxLength={2000}
                    value={reason} onChange={(e) => setReason(e.target.value)} />
                  <div className="flex gap-2">
                    <button type="button" className="btn-danger text-sm" disabled={busy || !reason.trim()} onClick={() => withdraw(r.id)}>
                      {busy ? t('withdrawing') : t('confirm')}
                    </button>
                    <button type="button" className="btn-ghost text-sm" onClick={() => setConfirming(null)} disabled={busy}>
                      {t('keep')}
                    </button>
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
