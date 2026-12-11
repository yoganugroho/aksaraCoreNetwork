'use client';

/**
 * /dashboard/submit with no `?journal=`: pick one of the journals open for
 * submissions, then go on to JournalSubmitStart. No AI involved; the AI
 * pre-review wizard is linked below as an optional extra, only when the
 * signed-in user could run it.
 */
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { aiProvidersApi, publicJournalsApi, type OpenJournal } from '@/lib/api';
import { personalAiBlock } from '@/lib/ai-runs';

export default function JournalPicker() {
  const t = useTranslations('submissions.journalPicker');
  const [journals, setJournals] = useState<OpenJournal[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [aiReady, setAiReady] = useState(false);

  useEffect(() => {
    let cancelled = false;
    publicJournalsApi
      .listOpen()
      .then((res) => { if (!cancelled) setJournals(res.data); })
      .catch(() => { if (!cancelled) setFailed(true); });
    aiProvidersApi
      .list()
      .then((res) => { if (!cancelled) setAiReady(personalAiBlock(res.data) === null); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);

  return (
    <div className="space-y-6">
      {failed ? (
        <p role="alert" className="notice notice-danger">{t('loadFailed')}</p>
      ) : journals === null ? (
        <p className="text-text-muted" aria-busy="true">{t('loading')}</p>
      ) : journals.length === 0 ? (
        <p className="card p-8 text-center text-text-muted">{t('empty')}</p>
      ) : (
        <ul className="card divide-y divide-border-subtle">
          {journals.map((j) => (
            <li key={j.short_name}>
              <Link
                href={`/dashboard/submit?journal=${encodeURIComponent(j.short_name)}`}
                className="block px-5 py-4 card-interactive"
              >
                <span className="font-medium text-text">{j.name}</span>
                {j.publisher && <span className="text-sm text-text-muted"> · {j.publisher}</span>}
                {j.description && (
                  <span className="block mt-1 text-sm text-text-muted line-clamp-2">{j.description}</span>
                )}
              </Link>
            </li>
          ))}
        </ul>
      )}

      {aiReady && (
        <p className="text-sm text-text-muted">
          {t.rich('aiPrompt', {
            link: (chunks) => (
              <Link href="/dashboard/submit/ai-review" className="text-brand underline underline-offset-4">
                {chunks}
              </Link>
            ),
          })}
        </p>
      )}
    </div>
  );
}
