'use client';

/**
 * A journal's issues (SPEC-publishing R1; task PB6), newest first, and a form
 * for a new one. For the journal manager and the editor-in-chief.
 */
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useParams } from 'next/navigation';
import PageHeader from '@/components/PageHeader';
import { apiErrorMessage } from '@/lib/api';
import { type Issue, issueLabel } from '@/lib/publishing';
import { publishingApi } from '@/lib/publishing-api';
import { useDates } from '@/i18n/hooks';

export default function IssuesPage() {
  const { day } = useDates();
  const { id } = useParams<{ id: string }>();
  const t = useTranslations('publishing');
  const tc = useTranslations('common');
  const [issues, setIssues] = useState<Issue[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [volume, setVolume] = useState('');
  const [number, setNumber] = useState('');
  const [year, setYear] = useState(String(new Date().getFullYear()));
  const [title, setTitle] = useState('');
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    publishingApi.issues(id)
      .then((r) => setIssues(r.data))
      .catch((err) => setError(apiErrorMessage(err, t('issues.loadFailed'), t('denied'))));
  }, [id, t]);

  useEffect(load, [load]);

  const create = async () => {
    setBusy(true);
    setFormError(null);
    try {
      await publishingApi.createIssue(id, {
        volume: volume.trim() ? Number(volume) : null,
        number: number.trim() || null,
        year: Number(year),
        title: title.trim() || null,
        cover_date: null,
      });
      setVolume('');
      setNumber('');
      setTitle('');
      load();
    } catch (err) {
      setFormError(apiErrorMessage(err, t('issues.createFailed'), t('denied')));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page">
      <PageHeader
        title={t('issues.title')}
        description={t('issues.description')}
        actions={
          <Link href={`/dashboard/journals/${id}/issues/import`} className="btn-secondary">
            {t('issues.importSheet')}
          </Link>
        }
      />

      {error && <p role="alert" className="notice notice-danger">{error}</p>}
      {!issues && !error && <p aria-busy="true" className="text-text-muted">{tc('loading')}</p>}

      {issues && (
        <div className="space-y-8">
          <form className="card flex flex-wrap items-end gap-3 p-5" aria-labelledby="new-issue"
            onSubmit={(e) => { e.preventDefault(); create(); }}>
            <h2 id="new-issue" className="w-full font-medium">{t('issues.new')}</h2>
            <div>
              <label htmlFor="volume" className="label-base">{t('issues.volume')}</label>
              <input id="volume" type="number" min={1} className="input-base w-24" value={volume}
                onChange={(e) => setVolume(e.target.value)} />
            </div>
            <div>
              <label htmlFor="number" className="label-base">{t('issues.number')}</label>
              <input id="number" className="input-base w-28" value={number} onChange={(e) => setNumber(e.target.value)} />
            </div>
            <div>
              <label htmlFor="year" className="label-base">{t('issues.year')}</label>
              <input id="year" type="number" className="input-base w-24" value={year} required
                onChange={(e) => setYear(e.target.value)} />
            </div>
            <div className="min-w-48 flex-1">
              <label htmlFor="issue-title" className="label-base">{t('issues.issueTitle')} <span className="text-text-muted">{t('optional')}</span></label>
              <input id="issue-title" className="input-base w-full" value={title} onChange={(e) => setTitle(e.target.value)} />
            </div>
            <button type="submit" className="btn-primary" disabled={busy || !year.trim()}>
              {busy ? t('issues.creating') : t('issues.create')}
            </button>
            {formError && <p role="alert" className="w-full text-sm text-danger">{formError}</p>}
          </form>

          {issues.length === 0 ? (
            <p className="text-sm text-text-muted">{t('issues.empty')}</p>
          ) : (
            <div className="card overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-text-muted">
                    <th className="p-3 font-medium">{t('issues.issueColumn')}</th>
                    <th className="p-3 font-medium">{t('issues.statusColumn')}</th>
                    <th className="p-3 font-medium">{t('issues.publishedColumn')}</th>
                  </tr>
                </thead>
                <tbody>
                  {issues.map((i) => (
                    <tr key={i.id} className="border-t border-border">
                      <td className="p-3">
                        <Link className="hover:underline" href={`/dashboard/journals/${id}/issues/${i.id}`}>{issueLabel(i, t)}</Link>
                      </td>
                      <td className="p-3">{i.status === 'PUBLISHED' ? t('issues.published') : t('issues.draft')}</td>
                      <td className="p-3 whitespace-nowrap">{day(i.published_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
