'use client';

/**
 * /dashboard/submit?journal=<short_name> (the journal site's Submit button):
 * check the journal is open and the address confirmed, then start a draft
 * and open the wizard (SPEC-submissions R1).
 */
import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { isAxiosError } from 'axios';
import { apiErrorMessage, publicJournalsApi } from '@/lib/api';
import { useAuth } from '@/contexts/AuthContext';
import { journalSubmitBlock, type JournalLookup } from '@/lib/journalSubmit';
import { submissionsApi } from '@/lib/submissions-api';

export default function JournalSubmitStart({ shortName }: { shortName: string }) {
  const router = useRouter();
  const t = useTranslations('submissions');
  const { user } = useAuth();
  const [lookup, setLookup] = useState<JournalLookup>({ status: 'loading' });
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    publicJournalsApi
      .get(shortName)
      .then((res) => { if (!cancelled) setLookup({ status: 'ok', journal: res.data }); })
      .catch((err: unknown) => {
        if (cancelled) return;
        setLookup({ status: isAxiosError(err) && err.response?.status === 404 ? 'not-found' : 'error' });
      });
    return () => { cancelled = true; };
  }, [shortName]);

  const block = journalSubmitBlock(lookup, user);

  const start = async () => {
    setStarting(true);
    setError(null);
    try {
      const { data } = await submissionsApi.start(shortName);
      router.push(`/dashboard/submissions/${data.id}/edit?step=start`);
    } catch (err) {
      setError(apiErrorMessage(err, t('journalStart.startFailed')));
      setStarting(false);
    }
  };

  if (lookup.status === 'loading') {
    return <p className="text-text-muted" aria-busy="true">{t('journalStart.loading')}</p>;
  }
  if (block) {
    return (
      <div role="alert" className="card p-8 text-center space-y-2">
        <h2 className="text-xl font-semibold">{t('journalStart.blocked')}</h2>
        <p className="text-text-muted max-w-md mx-auto">
          {t(`start.block.${block}`, { journal: lookup.status === 'ok' ? lookup.journal.name : '' })}
        </p>
      </div>
    );
  }
  const journal = lookup.status === 'ok' ? lookup.journal : null;
  return (
    <div className="card p-8 space-y-4">
      <h2 className="text-xl font-semibold">{t('journalStart.title', { journal: journal?.name ?? '' })}</h2>
      <p className="text-text-muted">{t('journalStart.intro')}</p>
      <button type="button" className="btn-primary" onClick={start} disabled={starting}>
        {starting ? t('journalStart.starting') : t('journalStart.start')}
      </button>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </div>
  );
}
