'use client';

/**
 * Review rounds for the handling editor and the editors-in-chief
 * (SPEC-peer-review R1–R3; task P8): the review copy and its confirmation,
 * the authors' suggested and excluded reviewers, the invite form, each
 * invitation's status and actions, and closing or reopening the round.
 * A round is started from desk review ("Send to review").
 */
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useParams } from 'next/navigation';
import PageHeader from '@/components/PageHeader';
import AssignmentList from '@/components/peer-review/AssignmentList';
import InviteForm from '@/components/peer-review/InviteForm';
import PoolPanel from '@/components/pool/PoolPanel';
import ReviewCopyPanel from '@/components/peer-review/ReviewCopyPanel';
import RoundControls from '@/components/peer-review/RoundControls';
import Timeline from '@/components/workflow/Timeline';
import { apiErrorMessage } from '@/lib/api';
import { type Assignment, type Round, isOpen, pickRound } from '@/lib/peer-review';
import { peerReviewApi } from '@/lib/peer-review-api';
import type { SubmissionDetail } from '@/lib/submissions';
import { useStaffStateLabel } from '@/i18n/hooks';
import { workflowApi } from '@/lib/workflow-api';

export default function ReviewRoundsPage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations('peerReview.rounds');
  const tc = useTranslations('common');
  const te = useTranslations('editorial');
  const staffStateLabel = useStaffStateLabel();
  const [submission, setSubmission] = useState<SubmissionDetail | null>(null);
  const [rounds, setRounds] = useState<Round[] | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [assignments, setAssignments] = useState<Assignment[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  const load = useCallback(() => {
    Promise.all([workflowApi.desk(id), peerReviewApi.rounds(id)])
      .then(([desk, r]) => {
        setSubmission(desk.data.submission);
        setRounds(r.data);
        setVersion((v) => v + 1);
      })
      .catch((err) => setError(apiErrorMessage(err, t('loadFailed'), t('denied'))));
  }, [id, t]);

  useEffect(load, [load]);

  const round = rounds ? pickRound(rounds, selected) : null;

  useEffect(() => {
    if (!round) return;
    peerReviewApi.invitations(id, round.number)
      .then((r) => setAssignments(r.data))
      .catch((err) => setError(apiErrorMessage(err, t('invitationsFailed'), t('denied'))));
  }, [id, round?.number, version]); // eslint-disable-line react-hooks/exhaustive-deps

  const title = submission?.submitted?.texts[0]?.title;

  return (
    <div className="page">
      <PageHeader
        className="mb-6"
        eyebrow={submission && (
          <Link href={`/dashboard/journals/${submission.journal_id}/queue`} className="hover:underline">
            {t('queueCrumb', { journal: submission.journal_name })}
          </Link>
        )}
        title={submission ? t('titleOf', { number: submission.display_number ?? te('submission.title') }) : t('title')}
        description={title}
        actions={rounds && rounds.length > 0 && (
          <div className="flex flex-wrap gap-2">
            <Link href={`/dashboard/manuscripts/${id}/review-rounds/reviews`} className="btn-secondary">{t('reviews')}</Link>
            {submission?.editorial_state === 'AWAITING_DECISION' && (
              <Link href={`/dashboard/manuscripts/${id}/decision`} className="btn-primary">{t('decision')}</Link>
            )}
          </div>
        )}
      />
      {error && <p role="alert" className="notice notice-danger">{error}</p>}
      {!rounds && !error && <p aria-busy="true" className="text-text-muted">{tc('loading')}</p>}

      {rounds && rounds.length === 0 && (
        <p className="text-text-muted">
          {t.rich('noneYet', { link: (c) => <Link href={`/dashboard/manuscripts/${id}/desk`} className="link">{c}</Link> })}
        </p>
      )}

      {submission && round && rounds && (
        <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_22rem]">
          <div className="min-w-0 space-y-8">
            {rounds.length > 1 && (
              <nav aria-label={t('nav')} className="flex flex-wrap gap-2">
                {[...rounds].sort((a, b) => a.number - b.number).map((r) => (
                  <button key={r.id} type="button" aria-current={r.id === round.id ? 'page' : undefined}
                    className={r.id === round.id ? 'btn-primary' : 'btn-secondary'}
                    onClick={() => setSelected(r.number)}>
                    {t('round', { number: r.number })}
                  </button>
                ))}
              </nav>
            )}

            <section aria-labelledby="round-heading" className="space-y-1 text-sm">
              <h2 id="round-heading" className="font-display text-lg">{t('round', { number: round.number })}</h2>
              <p className="text-text-muted">
                {t('summary', {
                  version: round.version_number,
                  blind: round.blind_mode === 'DOUBLE_BLIND' ? 'double' : 'single',
                  open: isOpen(round) ? 'yes' : 'no',
                  invited: round.invited,
                  accepted: round.accepted,
                  submitted: round.submitted,
                })}
              </p>
            </section>

            <ReviewCopyPanel manuscriptId={id} round={round} onConfirmed={load} />

            <section aria-labelledby="reviewers-heading" className="space-y-3">
              <h3 id="reviewers-heading" className="font-medium">{t('reviewers')}</h3>
              <AssignmentList assignments={assignments} roundOpen={isOpen(round)} onChange={load} />
            </section>

            <PoolPanel manuscriptId={id} journalId={submission.journal_id} roundNumber={round.number}
              roundOpen={isOpen(round)} releasable={round.releasable} assignments={assignments} onChange={load} />

            {isOpen(round) && (
              <InviteForm manuscriptId={id} roundNumber={round.number} ready={round.releasable}
                suggestions={submission.reviewer_suggestions ?? []} assignments={assignments} onInvited={load} />
            )}
          </div>

          <aside className="space-y-8">
            <section className="space-y-1 text-sm">
              <p><span className="text-text-muted">{t('state')}</span>{staffStateLabel(submission.editorial_state)}</p>
              <p>
                <Link href={`/dashboard/journals/${submission.journal_id}/submissions/${id}`} className="link">
                  {t('theSubmission')}
                </Link>
              </p>
            </section>
            <RoundControls manuscriptId={id} rounds={rounds} round={round} onChange={load} />
            <Timeline manuscriptId={id} refreshKey={version} />
          </aside>
        </div>
      )}
    </div>
  );
}
