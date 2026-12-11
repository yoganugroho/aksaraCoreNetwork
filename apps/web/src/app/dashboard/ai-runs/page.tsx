'use client';

/**
 * My AI runs (SPEC-ai-gateway R4; task G10): the caller's personal-mode
 * runs, and their jobs from before the ledger, listed as they were.
 */

import PageHeader from '@/components/PageHeader';
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { ArrowLeftIcon } from '@heroicons/react/24/outline';
import { useTranslations } from 'next-intl';
import { useDates } from '@/i18n/hooks';
import { AIRunRead, aiRunsApi, apiErrorMessage, PreLedgerJob } from '@/lib/api';
import {
  AI_RUNS_PAGE_SIZE,
  assistantLabel,
  costUsd,
  providerLabel,
  refusalReason,
} from '@/lib/ai-runs';

export default function MyAIRunsPage() {
  const t = useTranslations('aiRuns');
  const ta = useTranslations('ai');
  const { dateTime, usd } = useDates();
  const cost = (value: string | number | null) => {
    const n = costUsd(value);
    return n === null ? ta('unknownCost') : usd(n);
  };
  const [runs, setRuns] = useState<AIRunRead[]>([]);
  const [oldJobs, setOldJobs] = useState<PreLedgerJob[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async (before?: string) => {
    setError('');
    try {
      const res = await aiRunsApi.listMine({ limit: AI_RUNS_PAGE_SIZE, ...(before ? { before } : {}) });
      setRuns((prev) => (before ? [...prev, ...res.data.items] : res.data.items));
      if (!before) setOldJobs(res.data.before_ledger);
      setCursor(res.data.next_cursor);
    } catch (err) {
      setError(apiErrorMessage(err, t('loadFailed')));
    }
  }, [t]);

  useEffect(() => {
    load().finally(() => setIsLoading(false));
  }, [load]);

  const loadMore = async () => {
    if (cursor === null) return;
    setIsLoadingMore(true);
    await load(cursor);
    setIsLoadingMore(false);
  };

  return (
    <div className="page">
      <Link href="/dashboard/providers" className="btn-ghost text-sm inline-flex items-center gap-2 px-2 py-2">
        <ArrowLeftIcon className="w-4 h-4" /> {t('back')}
      </Link>
      <PageHeader
        className="mt-4 mb-6"
        eyebrow={t('eyebrow')}
        title={t('title')}
        description={t('description')}
      />

      {error && <p role="alert" className="text-sm text-danger mb-3">{error}</p>}

      {isLoading ? (
        <div className="card p-5"><div className="skeleton h-6 w-full rounded" /></div>
      ) : runs.length === 0 && oldJobs.length === 0 ? (
        <div className="card p-12 text-center">
          <p className="text-sm text-text-subtle">{t('empty')}</p>
        </div>
      ) : (
        <>
          {runs.length > 0 && (
            <div className="card overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-text-subtle">
                  <tr>
                    <th className="px-4 py-2 font-medium">{ta('columns.time')}</th>
                    <th className="px-4 py-2 font-medium">{ta('columns.assistant')}</th>
                    <th className="px-4 py-2 font-medium">{ta('columns.status')}</th>
                    <th className="px-4 py-2 font-medium">{ta('columns.providerModel')}</th>
                    <th className="px-4 py-2 font-medium text-right">{ta('columns.tokens')}</th>
                    <th className="px-4 py-2 font-medium text-right">{ta('columns.cost')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-subtle">
                  {runs.map((r) => (
                    <tr key={r.id} className="align-top">
                      <td className="px-4 py-2 text-text-subtle whitespace-nowrap">
                        <time dateTime={r.created_at}>{dateTime(r.created_at)}</time>
                      </td>
                      <td className="px-4 py-2 text-text">
                        {assistantLabel(r.assistant, ta)}
                        {r.manuscript_id && (
                          <Link href={`/dashboard/manuscripts/${r.manuscript_id}`} className="block text-xs text-text-muted underline hover:text-text">
                            {ta('manuscript')}
                          </Link>
                        )}
                      </td>
                      <td className="px-4 py-2 text-text">
                        {ta.has(`runStatus.${r.status}`) ? ta(`runStatus.${r.status}`) : r.status}
                        {r.status === 'REFUSED' && r.reason && (
                          <span className="block text-xs text-text-subtle">{refusalReason(r.reason, ta)}</span>
                        )}
                      </td>
                      <td className="px-4 py-2 text-text">
                        {r.provider ? ta('providerModel', { provider: providerLabel(r.provider), model: r.model ?? '—' }) : '—'}
                      </td>
                      <td className="px-4 py-2 text-right text-text whitespace-nowrap">
                        {r.tokens_in === null ? '—' : ta('tokens', { in: r.tokens_in, out: r.tokens_out ?? 0 })}
                      </td>
                      <td className="px-4 py-2 text-right text-text">{r.status === 'SUCCEEDED' ? cost(r.cost_usd) : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {cursor !== null && (
            <div className="mt-4 text-center">
              <button onClick={loadMore} disabled={isLoadingMore} className="btn-ghost text-sm px-4 py-2">
                {isLoadingMore ? ta('loading') : ta('more')}
              </button>
            </div>
          )}

          {oldJobs.length > 0 && (
            <section className="mt-10" aria-labelledby="before-ledger-heading">
              <h2 id="before-ledger-heading" className="font-semibold text-text mb-1">{t('beforeLedger')}</h2>
              <p className="text-sm text-text-muted mb-3">{t('beforeHelp')}</p>
              <ul className="card divide-y divide-border-subtle">
                {oldJobs.map((j) => (
                  <li key={j.job_id} className="px-5 py-3 flex flex-col sm:flex-row sm:items-baseline gap-1 sm:gap-4 text-sm">
                    <time dateTime={j.created_at} className="text-xs text-text-subtle whitespace-nowrap sm:w-44">
                      {dateTime(j.created_at)}
                    </time>
                    <span className="flex-1 text-text">
                      {t.has(`jobs.${j.job_type}`) ? t(`jobs.${j.job_type}`) : j.job_type}
                      {t('jobStatus', { status: j.status.toLowerCase() })}
                      {j.provider && <> · {ta('providerModel', { provider: providerLabel(j.provider), model: j.model ?? '—' })}</>}
                      {j.tokens_in !== null && t('jobTokens', { in: j.tokens_in, out: j.tokens_out ?? 0 })}
                    </span>
                    <Link href={`/dashboard/manuscripts/${j.manuscript_id}`} className="text-xs text-text-muted underline hover:text-text">
                      {ta('manuscript')}
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </div>
  );
}
