'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { useDates } from '@/i18n/hooks';
import PageHeader from '@/components/PageHeader';
import { ArrowLeftIcon } from '@heroicons/react/24/outline';
import { apiErrorMessage, eventsApi, httpStatus, journalsApi, JournalEvent, JournalRead } from '@/lib/api';
import { EVENT_TYPE_FILTERS, EVENTS_PAGE_SIZE, eventSentence } from '@/lib/events';

type LoadState = 'loading' | 'ready' | 'forbidden' | 'not-found' | 'error';

export default function JournalActivityPage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations('activity');
  const { dateTime } = useDates();

  const [journal, setJournal] = useState<JournalRead | null>(null);
  const [events, setEvents] = useState<JournalEvent[]>([]);
  const [cursor, setCursor] = useState<number | null>(null);
  const [typePrefix, setTypePrefix] = useState('');
  const [loadState, setLoadState] = useState<LoadState>('loading');
  const [loadError, setLoadError] = useState('');
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState('');

  const params = useCallback(
    (before?: number) => ({
      limit: EVENTS_PAGE_SIZE,
      ...(typePrefix ? { type: typePrefix } : {}),
      ...(before !== undefined ? { before } : {}),
    }),
    [typePrefix],
  );

  const loadFirstPage = useCallback(async () => {
    setLoadState('loading');
    try {
      const [journalRes, eventsRes] = await Promise.all([
        journalsApi.get(id),
        eventsApi.listJournal(id, params()),
      ]);
      setJournal(journalRes.data);
      setEvents(eventsRes.data.items);
      setCursor(eventsRes.data.next_cursor);
      setLoadState('ready');
    } catch (err) {
      const status = httpStatus(err);
      if (status === 403) setLoadState('forbidden');
      else if (status === 404 || status === 422) setLoadState('not-found');
      else {
        setLoadError(apiErrorMessage(err, t('loadFailed')));
        setLoadState('error');
      }
    }
  }, [id, params, t]);

  useEffect(() => { loadFirstPage(); }, [loadFirstPage]);

  const loadMore = async () => {
    if (cursor === null) return;
    setIsLoadingMore(true);
    setMoreError('');
    try {
      const res = await eventsApi.listJournal(id, params(cursor));
      setEvents((prev) => [...prev, ...res.data.items]);
      setCursor(res.data.next_cursor);
    } catch (err) {
      setMoreError(apiErrorMessage(err, t('moreFailed')));
    } finally {
      setIsLoadingMore(false);
    }
  };

  const backLink = (
    <Link href="/dashboard/journal-specs" className="btn-ghost text-sm inline-flex items-center gap-2 px-2 py-2">
      <ArrowLeftIcon className="w-4 h-4" /> {t('back')}
    </Link>
  );

  if (loadState === 'loading') {
    return (
      <div className="page space-y-3">
        {[1, 2, 3].map((i) => (
          <div key={i} className="card p-5"><div className="skeleton h-6 w-full rounded" /></div>
        ))}
      </div>
    );
  }

  if (loadState !== 'ready') {
    const message = loadState === 'forbidden' ? t('forbidden') : loadState === 'not-found' ? t('notFound') : loadError;
    return (
      <div className="page">
        {backLink}
        <div className="card p-8 mt-4 text-center">
          <p className="font-medium text-text mb-1">
            {loadState === 'forbidden' ? t('forbiddenTitle') : loadState === 'not-found' ? t('notFoundTitle') : t('errorTitle')}
          </p>
          <p role="alert" className="text-sm text-text-subtle">{message}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="page">
      {backLink}
      <PageHeader
        className="mt-4 mb-6"
        eyebrow={journal?.name}
        title={t('title')}
        description={t('description')}
        actions={
          <select
            value={typePrefix}
            onChange={(e) => setTypePrefix(e.target.value)}
            className="input-base sm:w-56"
            aria-label={t('type')}
          >
            {EVENT_TYPE_FILTERS.map((f) => (
              <option key={f.prefix} value={f.prefix}>{t(`filters.${f.id}`)}</option>
            ))}
          </select>
        }
      />

      {events.length === 0 ? (
        <div className="card p-12 text-center">
          <p className="text-sm text-text-subtle">{t('empty')}</p>
        </div>
      ) : (
        <ol className="card divide-y divide-border-subtle">
          {events.map((ev) => (
            <li key={ev.id} className="px-5 py-4 flex flex-col sm:flex-row sm:items-baseline gap-1 sm:gap-4">
              <time dateTime={ev.occurred_at} className="text-xs text-text-subtle whitespace-nowrap sm:w-44 flex-shrink-0">
                {dateTime(ev.occurred_at)}
              </time>
              <span className="text-sm text-text flex-1">
                {eventSentence(ev, t)}
                {ev.manuscript_id && (
                  <Link
                    href={`/dashboard/manuscripts/${ev.manuscript_id}`}
                    className="ml-2 text-xs text-text-muted underline hover:text-text"
                  >
                    {t('viewManuscript')}
                  </Link>
                )}
              </span>
            </li>
          ))}
        </ol>
      )}

      {moreError && <p role="alert" className="text-sm text-danger mt-3">{moreError}</p>}
      {cursor !== null && (
        <div className="mt-4 text-center">
          <button onClick={loadMore} disabled={isLoadingMore} className="btn-ghost text-sm px-4 py-2">
            {isLoadingMore ? t('loading') : t('more')}
          </button>
        </div>
      )}
    </div>
  );
}
