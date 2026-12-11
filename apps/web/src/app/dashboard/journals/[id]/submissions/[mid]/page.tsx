'use client';

/** One submission, as the journal's staff see it (SPEC-submissions R9). */
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useParams } from 'next/navigation';
import PageHeader from '@/components/PageHeader';
import SubmissionDetailView from '@/components/submission/SubmissionDetailView';
import EditorsControl from '@/components/workflow/EditorsControl';
import Timeline from '@/components/workflow/Timeline';
import { useAuth } from '@/contexts/AuthContext';
import { apiErrorMessage } from '@/lib/api';
import type { SubmissionDetail } from '@/lib/submissions';
import { submissionsApi } from '@/lib/submissions-api';
import { type Editor, canAssignEditors, canDeskReview } from '@/lib/workflow';

// States in which the manuscript has review rounds to manage (peer-review P8)
const REVIEW_STATES = new Set(['UNDER_REVIEW', 'AWAITING_DECISION']);

export default function JournalSubmissionPage() {
  const { id, mid } = useParams<{ id: string; mid: string }>();
  const [detail, setDetail] = useState<SubmissionDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editors, setEditors] = useState<Editor[]>([]);
  const [changed, setChanged] = useState(0);
  const { user } = useAuth();
  const t = useTranslations('editorial.submission');
  const tc = useTranslations('common');
  const te = useTranslations('editorial');

  useEffect(() => {
    submissionsApi.journalDetail(id, mid)
      .then((r) => setDetail(r.data))
      .catch((err) => setError(apiErrorMessage(err, t('loadFailed'))));
  }, [id, mid, changed, t]);

  return (
    <div className="page">
      <PageHeader
        className="mb-6"
        eyebrow={<Link href={`/dashboard/journals/${id}/submissions`} className="hover:underline">{te('submissions.title')}</Link>}
        title={detail?.display_number ?? t('title')}
        actions={detail && canDeskReview(user, id, editors) && (
          <div className="flex flex-wrap gap-2">
            {REVIEW_STATES.has(detail.editorial_state) && (
              <Link href={`/dashboard/manuscripts/${mid}/review-rounds`} className="btn-secondary">{t('peerReview')}</Link>
            )}
            {detail.editorial_state === 'AWAITING_DECISION' && (
              <Link href={`/dashboard/manuscripts/${mid}/decision`} className="btn-secondary">{t('decision')}</Link>
            )}
            <Link href={`/dashboard/manuscripts/${mid}/desk`} className="btn-primary">{t('deskReview')}</Link>
          </div>
        )}
      />
      {error && <p role="alert" className="notice notice-danger">{error}</p>}
      {!detail && !error && <p aria-busy="true" className="text-text-muted">{tc('loading')}</p>}
      {detail && (
        <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_22rem]">
          <div className="min-w-0">
            <SubmissionDetailView detail={detail} />
          </div>
          <aside className="space-y-8">
            <EditorsControl journalId={id} manuscriptId={mid} canManage={canAssignEditors(user, id)}
              onEditors={setEditors} onChange={() => setChanged((n) => n + 1)} />
            <Timeline manuscriptId={mid} refreshKey={changed} />
          </aside>
        </div>
      )}
    </div>
  );
}
