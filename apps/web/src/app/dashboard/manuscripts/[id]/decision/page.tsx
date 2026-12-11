'use client';

/**
 * The decision page (SPEC-decisions R2–R4; task D7), for the handling
 * editor and the editors-in-chief: every round's reviews side by side with
 * the recommendation counts, earlier decisions and recommendations, the
 * versions with the author's response to reviewers, and the letter. A
 * handling editor recommends what only the editor-in-chief may send.
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useParams } from 'next/navigation';
import PageHeader from '@/components/PageHeader';
import LetterEditor from '@/components/decisions/LetterEditor';
import RecommendForm from '@/components/decisions/RecommendForm';
import Timeline from '@/components/workflow/Timeline';
import { useAuth } from '@/contexts/AuthContext';
import { apiErrorMessage } from '@/lib/api';
import {
  type DecisionContext,
  countsLine,
  deciderRoles,
  recommendableTypes,
  reviewsByRound,
  sendableTypes,
} from '@/lib/decisions';
import { decisionsApi } from '@/lib/decisions-api';
import { inProduction } from '@/lib/production';
import { ratings } from '@/lib/peer-review';
import { useDates, useDecisionTypeLabel, useRecommendationLabel, useStaffStateLabel } from '@/i18n/hooks';
import { filesApi } from '@/lib/submissions-api';
import type { DeskContext } from '@/lib/workflow';
import { workflowApi } from '@/lib/workflow-api';

export default function DecisionPage() {
  const { day } = useDates();
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const t = useTranslations('decisions');
  const tp = useTranslations('peerReview');
  const tc = useTranslations('common');
  const te = useTranslations('editorial');
  const typeLabel = useDecisionTypeLabel();
  const recommendationLabel = useRecommendationLabel();
  const staffStateLabel = useStaffStateLabel();
  const [desk, setDesk] = useState<DeskContext | null>(null);
  const [context, setContext] = useState<DecisionContext | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  const load = useCallback(() => {
    Promise.all([workflowApi.desk(id), decisionsApi.context(id)])
      .then(([d, c]) => {
        setDesk(d.data);
        setContext(c.data);
        setVersion((v) => v + 1);
      })
      .catch((err) => setError(apiErrorMessage(err, t('page.loadFailed'), t('page.denied'))));
  }, [id, t]);

  useEffect(load, [load]);

  const s = desk?.submission;
  const roles = useMemo(
    () => (s && desk ? deciderRoles(user, s.journal_id, desk.editors) : []),
    [user, s, desk],
  );
  const sendable = useMemo(() => sendableTypes(roles), [roles]);
  const recommendable = useMemo(() => recommendableTypes(roles), [roles]);
  const deciding = s?.editorial_state === 'AWAITING_DECISION';

  const download = async (fileId: string) => {
    try {
      const { data } = await filesApi.downloadLink(fileId);
      window.open(filesApi.absolute(data.url), '_blank', 'noopener');
    } catch (err) {
      setError(apiErrorMessage(err, t('fileFailed')));
    }
  };

  const fileList = (files: { id: string; original_filename: string }[]) => (
    <ul className="text-sm space-y-1">
      {files.map((f) => (
        <li key={f.id}>
          <button type="button" className="link" onClick={() => download(f.id)}>{f.original_filename}</button>
        </li>
      ))}
    </ul>
  );

  return (
    <div className="page">
      <PageHeader
        className="mb-6"
        eyebrow={s && (
          <Link href={`/dashboard/journals/${s.journal_id}/queue`} className="hover:underline">{t('page.queueCrumb', { journal: s.journal_name })}</Link>
        )}
        title={s ? t('page.titleOf', { number: s.display_number ?? te('submission.title') }) : t('page.title')}
        description={s?.submitted?.texts[0]?.title}
        actions={
          <div className="flex gap-2">
            <Link href={`/dashboard/manuscripts/${id}/review-rounds`} className="btn-secondary">{t('page.peerReview')}</Link>
            {s && inProduction(s.editorial_state) && (
              <Link href={`/dashboard/manuscripts/${id}/production`} className="btn-primary">{t('page.production')}</Link>
            )}
          </div>
        }
      />
      {error && <p role="alert" className="notice notice-danger">{error}</p>}
      {!context && !error && <p aria-busy="true" className="text-text-muted">{tc('loading')}</p>}

      {context && s && (
        <div className="space-y-10">
          <section aria-labelledby="reviews-heading" className="space-y-4">
            <h2 id="reviews-heading" className="font-display text-lg">{t('page.reviews')}</h2>
            {context.reviews.length === 0 && <p className="text-text-muted">{t('page.noReviews')}</p>}
            {reviewsByRound(context.reviews).map((g) => {
              const counts = context.recommendation_counts.find((c) => c.round_number === g.round)?.counts ?? {};
              return (
                <div key={g.round} className="space-y-3">
                  <p className="text-sm">
                    <span className="font-medium">{t('page.round', { number: g.round })}</span>
                    <span className="text-text-muted"> · {countsLine(counts, t)}</span>
                  </p>
                  <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                    {g.reviews.map((r) => (
                      <article key={r.review_id} className="card space-y-3 min-w-0 p-5" aria-labelledby={`r-${r.review_id}`}>
                        <header className="space-y-1">
                          <h3 id={`r-${r.review_id}`} className="font-medium">
                            {r.alias ?? t('reviewer')} <span className="text-text-muted font-normal">· {r.reviewer_name}</span>
                          </h3>
                          <div className="flex flex-wrap gap-2">
                            <span className="badge badge-info">{recommendationLabel(r.recommendation)}</span>
                            {r.assistant_used && <span className="badge badge-warning">{t('page.assistantUsed')}</span>}
                          </div>
                        </header>
                        {ratings(r.answers).length > 0 && (
                          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
                            {ratings(r.answers).map((q) => (
                              <div key={q.id}>
                                <dt className="text-text-muted">{tp(`questions.${q.id}`)}</dt>
                                <dd>{tp('score', { score: q.score })}</dd>
                              </div>
                            ))}
                          </dl>
                        )}
                        <section>
                          <h4 className="label-base">{t('page.toAuthor')}</h4>
                          <p className="whitespace-pre-line text-sm">{r.comments_to_author || <span className="text-text-muted">{t('page.none')}</span>}</p>
                        </section>
                        {r.confidential_comments && (
                          <section className="notice notice-warning">
                            <h4 className="label-base">{t('page.confidential')}</h4>
                            <p className="whitespace-pre-line text-sm">{r.confidential_comments}</p>
                          </section>
                        )}
                        {r.attachments.length > 0 && (
                          <section>
                            <h4 className="label-base">{t('attachments')}</h4>
                            {fileList(r.attachments)}
                          </section>
                        )}
                      </article>
                    ))}
                  </div>
                </div>
              );
            })}
          </section>

          <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_22rem]">
            <div className="min-w-0 space-y-8">
              {!deciding && (
                <p className="notice">
                  {t('page.notDeciding', { state: staffStateLabel(s.editorial_state) })}
                </p>
              )}
              {deciding && sendable.length > 0 && (
                <LetterEditor manuscriptId={id} draft={context.draft} reviews={context.reviews}
                  types={sendable} aiOffered={context.ai_draft_offered} onChange={load} />
              )}
              {deciding && recommendable.length > 0 && (
                <RecommendForm manuscriptId={id} types={recommendable} onDone={load} />
              )}
            </div>

            <aside className="space-y-8">
              {context.recommendations.length > 0 && (
                <section aria-labelledby="recs-heading" className="space-y-2">
                  <h3 id="recs-heading" className="font-medium">{t('page.recommendations')}</h3>
                  <ul className="space-y-3 text-sm">
                    {context.recommendations.map((rec) => (
                      <li key={rec.id}>
                        <p>
                          <span className="font-medium">{typeLabel(rec.type)}</span>
                          <span className="text-text-muted">{t('page.recommendedBy', { name: rec.recommended_by ?? t('page.anEditor'), date: day(rec.recommended_at) })}</span>
                        </p>
                        <p className="whitespace-pre-line text-text-muted">{rec.note}</p>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              {context.decisions.length > 0 && (
                <section aria-labelledby="earlier-heading" className="space-y-2">
                  <h3 id="earlier-heading" className="font-medium">{t('page.decisionsSent')}</h3>
                  <ul className="space-y-3 text-sm">
                    {context.decisions.map((d) => (
                      <li key={d.id}>
                        <details>
                          <summary className="cursor-pointer">
                            {t('page.sentSummary', { type: typeLabel(d.type), version: d.version_number, date: day(d.sent_at) })}
                          </summary>
                          <p className="mt-2 text-text-muted">{t('page.sentBy', { name: d.sent_by ?? t('page.someEditor') })}</p>
                          <p className="mt-2 whitespace-pre-line">{d.letter_text}</p>
                        </details>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              <section aria-labelledby="versions-heading" className="space-y-2">
                <h3 id="versions-heading" className="font-medium">{t('page.versions')}</h3>
                <ul className="space-y-3 text-sm">
                  {context.versions.map((v) => (
                    <li key={v.number}>
                      <p>
                        {t('page.version', { number: v.number })}
                        {v.submitted_at && <span className="text-text-muted">{t('page.submitted', { date: day(v.submitted_at) })}</span>}
                      </p>
                      {(v.response_to_reviewers || v.response_files.length > 0) && (
                        <details className="mt-1">
                          <summary className="cursor-pointer">{t('page.response')}</summary>
                          {v.response_to_reviewers && (
                            <p className="mt-2 whitespace-pre-line text-text-muted">{v.response_to_reviewers}</p>
                          )}
                          {v.response_files.length > 0 && <div className="mt-2">{fileList(v.response_files)}</div>}
                        </details>
                      )}
                    </li>
                  ))}
                </ul>
              </section>

              <Timeline manuscriptId={id} refreshKey={version} />
            </aside>
          </div>
        </div>
      )}
    </div>
  );
}
