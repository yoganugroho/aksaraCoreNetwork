'use client';

/**
 * Crossref and DOAJ deposit badges for one article (tasks/indexing X14). The
 * badge is the target's latest attempt. `compact` is the issue list's row of
 * badges; the full view adds the problems, the stored log and Retry, and
 * re-checks every few seconds while a deposit is in flight.
 */
import { useCallback, useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import {
  BADGE,
  DEPOSIT_TARGETS,
  TARGET_LABELS,
  badgeState,
  canRetry,
  latestAttempt,
  type DepositAttempt,
  type DepositTarget,
} from '@/lib/indexing';
import { indexingApi } from '@/lib/indexing-api';
import { useDates } from '@/i18n/hooks';

const POLL_MS = 5000;

export default function DepositStatus({ articleId, compact = false }: { articleId: string; compact?: boolean }) {
  const t = useTranslations('indexing');
  const { dateTime } = useDates();
  const tc = useTranslations('common');
  const [attempts, setAttempts] = useState<DepositAttempt[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<DepositTarget | null>(null);

  const load = useCallback(() => {
    indexingApi.deposits(articleId)
      .then((r) => { setAttempts(r.data); setError(null); })
      .catch((err) => setError(apiErrorMessage(err, t('deposits.loadFailed'))));
  }, [articleId, t]);

  useEffect(load, [load]);

  const inFlight = attempts?.some((a) => badgeState(latestAttempt(attempts, a.target)) === 'PENDING') ?? false;
  useEffect(() => {
    if (compact || !inFlight) return;
    const timer = setInterval(load, POLL_MS);
    return () => clearInterval(timer);
  }, [compact, inFlight, load]);

  const retry = async (target: DepositTarget) => {
    setBusy(target);
    setError(null);
    try {
      const r = await indexingApi.retry(articleId, target);
      setAttempts((list) => [r.data, ...(list ?? [])]);
    } catch (err) {
      setError(apiErrorMessage(err, t('deposits.retryFailed', { target: TARGET_LABELS[target] })));
    } finally {
      setBusy(null);
    }
  };

  if (!attempts) {
    if (compact) return null;
    return error ? <p role="alert" className="text-sm text-danger">{error}</p> : <p aria-busy="true" className="text-sm text-text-muted">{tc('loading')}</p>;
  }

  if (compact) {
    return (
      <span className="flex flex-wrap gap-1">
        {DEPOSIT_TARGETS.map((target) => {
          const state = badgeState(latestAttempt(attempts, target));
          return (
            <span key={target} className={`badge ${BADGE[state].tone}`}>
              {t('deposits.badge', { target: TARGET_LABELS[target], state: t(`badge.${state}`) })}
            </span>
          );
        })}
      </span>
    );
  }

  return (
    <div className="space-y-4">
      <ul className="space-y-4">
        {DEPOSIT_TARGETS.map((target) => {
          const latest = latestAttempt(attempts, target);
          const state = badgeState(latest);
          const b = BADGE[state];
          return (
            <li key={target} className="space-y-2">
              <div className="flex flex-wrap items-center gap-3">
                <span className="w-20 font-medium">{TARGET_LABELS[target]}</span>
                <span role="status" className={`badge ${b.tone}`}>{t(`badge.${state}`)}</span>
                {latest?.doi && <span className="font-mono text-sm text-text-muted">{latest.doi}</span>}
                {latest?.finished_at && (
                  <span className="text-xs text-text-muted">{dateTime(latest.finished_at)}</span>
                )}
                {canRetry(latest) && (
                  <button type="button" className="btn-secondary text-sm" disabled={busy !== null} onClick={() => retry(target)}>
                    {busy === target ? t('deposits.sending') : state === 'NOT_SENT' ? t('deposits.sendNow') : t('deposits.retry')}
                  </button>
                )}
              </div>
              {state === 'FAILED' && latest && latest.messages.length > 0 && (
                <ul className="notice notice-danger list-disc space-y-1 pl-8 text-sm">
                  {latest.messages.map((m, i) => <li key={i}>{m}</li>)}
                </ul>
              )}
              {latest?.response_log && (
                <details className="text-sm">
                  <summary className="cursor-pointer text-text-muted">{t('deposits.log', { target: TARGET_LABELS[target] })}</summary>
                  <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap rounded bg-surface-sunken p-3 font-mono text-xs">
                    {latest.response_log}
                  </pre>
                </details>
              )}
            </li>
          );
        })}
      </ul>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </div>
  );
}
