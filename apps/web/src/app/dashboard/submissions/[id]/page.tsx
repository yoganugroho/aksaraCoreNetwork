'use client';

/** One of my submissions, read-only (the author view, SPEC-submissions R9),
 * with its decision letters (SPEC-decisions R6) and, once accepted, its
 * production (SPEC-production; task T6). */
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useTranslations } from 'next-intl';
import PageHeader from '@/components/PageHeader';
import AuthorDecisions from '@/components/decisions/AuthorDecisions';
import ProductionPanel from '@/components/production/ProductionPanel';
import SubmissionDetailView from '@/components/submission/SubmissionDetailView';
import Timeline from '@/components/workflow/Timeline';
import { apiErrorMessage } from '@/lib/api';
import { inProduction } from '@/lib/production';
import type { SubmissionDetail } from '@/lib/submissions';
import { submissionsApi } from '@/lib/submissions-api';

export default function MySubmissionPage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations('submissions.one');
  const [detail, setDetail] = useState<SubmissionDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    submissionsApi.mineDetail(id)
      .then((r) => setDetail(r.data))
      .catch((err) => setError(apiErrorMessage(err, t('loadFailed'))));
  }, [id, t]);

  return (
    <div className="page">
      <PageHeader
        className="mb-6"
        eyebrow={<Link href="/dashboard/submissions" className="hover:underline">{t('mine')}</Link>}
        title={detail?.display_number ?? t('title')}
      />
      {error && <p role="alert" className="notice notice-danger">{error}</p>}
      {!detail && !error && <p aria-busy="true" className="text-text-muted">{t('loading')}</p>}
      {detail && (
        <div className="space-y-8">
          {inProduction(detail.editorial_state) && <ProductionPanel manuscriptId={id} audience="author" />}
          {detail.submitted && <AuthorDecisions manuscriptId={id} />}
          <SubmissionDetailView detail={detail} />
          {detail.submitted && <Timeline manuscriptId={id} />}
        </div>
      )}
    </div>
  );
}
