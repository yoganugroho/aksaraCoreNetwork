'use client';

/** The manuscript's history (SPEC-editorial-workflow R5). The API picks the view: staff, author or reviewer. */
import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import { type TimelineEntry, timelineEntries } from '@/lib/workflow';
import { workflowApi } from '@/lib/workflow-api';
import { useDates } from '@/i18n/hooks';

export default function Timeline({ manuscriptId, refreshKey = 0 }: { manuscriptId: string; refreshKey?: number }) {
  const { dateTime: when } = useDates();
  const t = useTranslations('timeline');
  const tc = useTranslations('common');
  const [entries, setEntries] = useState<TimelineEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    workflowApi.timeline(manuscriptId)
      .then((r) => setEntries(timelineEntries(r.data, t)))
      .catch((err) => setError(apiErrorMessage(err, t('loadFailed'))));
  }, [manuscriptId, refreshKey, t]);

  return (
    <section aria-labelledby="timeline-heading">
      <h3 id="timeline-heading" className="font-medium mb-2">{t('title')}</h3>
      {error && <p className="text-sm text-text-muted">{error}</p>}
      {!entries && !error && <p aria-busy="true" className="text-sm text-text-muted">{tc('loading')}</p>}
      {entries && entries.length === 0 && <p className="text-sm text-text-muted">{t('empty')}</p>}
      {entries && entries.length > 0 && (
        <ol className="space-y-2 border-l border-border pl-4 text-sm">
          {entries.map((e) => (
            <li key={e.key}>
              <time dateTime={e.at} className="block text-xs text-text-muted">{when(e.at)}</time>
              {e.text}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
