'use client';

/** The journal's submissions, for its staff (SPEC-submissions R9, task S11). Drafts aren't listed. */
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useParams } from 'next/navigation';
import PageHeader from '@/components/PageHeader';
import { apiErrorMessage } from '@/lib/api';
import { useDates, useStaffStateLabel } from '@/i18n/hooks';
import { STATES as ALL_STATES, stateTone, type SubmissionPage } from '@/lib/submissions';
import { submissionsApi } from '@/lib/submissions-api';

const PAGE_SIZE = 20;
const STATES = ALL_STATES.filter((s) => s !== 'DRAFT');

export default function JournalSubmissionsPage() {
  const stateLabel = useStaffStateLabel();
  const t = useTranslations('editorial');
  const { day } = useDates();
  const tc = useTranslations('common');
  const { id } = useParams<{ id: string }>();
  const [state, setState] = useState('');
  const [page, setPage] = useState(1);
  const [data, setData] = useState<SubmissionPage | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    submissionsApi
      .journalList(id, { state: state || undefined, page, page_size: PAGE_SIZE })
      .then((r) => { if (!cancelled) { setData(r.data); setError(null); } })
      .catch((err) => {
        if (!cancelled) setError(apiErrorMessage(err, t('submissions.loadFailed'), t('submissions.forbidden')));
      });
    return () => { cancelled = true; };
  }, [id, state, page, t]);

  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  return (
    <div className="page">
      <PageHeader eyebrow={t('journal')} title={t('submissions.title')} />

      <div className="mb-4 flex items-center gap-3">
        <label htmlFor="state" className="text-sm text-text-muted">{t('submissions.state')}</label>
        <select id="state" className="input-base" value={state} onChange={(e) => { setState(e.target.value); setPage(1); }}>
          <option value="">{t('submissions.all')}</option>
          {STATES.map((s) => <option key={s} value={s}>{stateLabel(s)}</option>)}
        </select>
        {data && <span className="text-sm text-text-muted">{t('submissions.total', { count: data.total })}</span>}
      </div>

      {error && <p role="alert" className="notice notice-danger">{error}</p>}
      {!data && !error && <p aria-busy="true" className="text-text-muted">{tc('loading')}</p>}
      {data && data.items.length === 0 && <p className="text-text-muted">{state ? t('submissions.emptyInState') : t('submissions.empty')}</p>}
      {data && data.items.length > 0 && (
        <div className="card overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-text-muted">
                <th className="p-3 font-medium">{t('columns.number')}</th>
                <th className="p-3 font-medium">{t('columns.title')}</th>
                <th className="p-3 font-medium">{t('columns.state')}</th>
                <th className="p-3 font-medium">{t('columns.version')}</th>
                <th className="p-3 font-medium">{t('columns.submitted')}</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((r) => (
                <tr key={r.id} className="border-t border-border-subtle">
                  <td className="p-3 font-mono whitespace-nowrap">
                    <Link href={`/dashboard/journals/${id}/submissions/${r.id}`} className="hover:underline">
                      {r.display_number ?? '—'}
                    </Link>
                  </td>
                  <td className="p-3">{r.title}</td>
                  <td className="p-3"><span className={`badge badge-${stateTone(r.editorial_state)}`}>{stateLabel(r.editorial_state)}</span></td>
                  <td className="p-3">{r.version_number}</td>
                  <td className="p-3 whitespace-nowrap">
                    {day(r.submitted_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {pages > 1 && (
        <nav aria-label={t('submissions.pages')} className="mt-4 flex items-center gap-3 text-sm">
          <button type="button" className="btn-ghost" disabled={page <= 1} onClick={() => setPage(page - 1)}>{t('submissions.previous')}</button>
          <span>{t('submissions.page', { page, pages })}</span>
          <button type="button" className="btn-ghost" disabled={page >= pages} onClick={() => setPage(page + 1)}>{t('submissions.next')}</button>
        </nav>
      )}
    </div>
  );
}
