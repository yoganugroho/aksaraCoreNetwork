'use client';

/** "My reviews" (SPEC-peer-review R4; task P9): every review I accepted, open ones first. */
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import PageHeader from '@/components/PageHeader';
import { apiErrorMessage } from '@/lib/api';
import { type AssignmentRow, assignmentRow, reviewerStatus, sortAssignments } from '@/lib/reviewer';
import { reviewerApi } from '@/lib/reviewer-api';
import { useDueLabel } from '@/i18n/hooks';

export default function MyReviewsPage() {
  const t = useTranslations('reviews');
  const tc = useTranslations('common');
  const dueLabel = useDueLabel();
  const [rows, setRows] = useState<AssignmentRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    reviewerApi.mine()
      .then((r) => setRows(sortAssignments(r.data.map(assignmentRow))))
      .catch((err) => setError(apiErrorMessage(err, t('mine.loadFailed'))));
  }, [t]);

  return (
    <div className="page">
      <PageHeader className="mb-6" title={t('mine.title')} description={t('mine.description')} />
      {error && <p role="alert" className="notice notice-danger">{error}</p>}
      {!rows && !error && <p aria-busy="true" className="text-text-muted">{tc('loading')}</p>}
      {rows && rows.length === 0 && (
        <p className="text-text-muted">{t('mine.empty')}</p>
      )}
      {rows && rows.length > 0 && (
        <ul className="space-y-3">
          {rows.map((r) => {
            const open = r.status === 'ACCEPTED' && r.round_open;
            return (
              <li key={r.id}>
                <Link href={`/dashboard/reviews/${r.id}`} className="card card-interactive block space-y-1">
                  <span className="block font-medium">{r.title}</span>
                  <span className="block text-sm text-text-muted">
                    {r.journal_name} · {r.alias} · {t(`status.${reviewerStatus(r)}`)}
                    {open && r.due_at && <> · {dueLabel(r.due_at)}</>}
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
