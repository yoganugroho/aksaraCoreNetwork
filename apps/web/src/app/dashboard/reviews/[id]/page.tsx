'use client';

/**
 * The reviewer portal (SPEC-peer-review R4, R5, AI; task P9): the review copy
 * beside the review form, the journal's guidelines and, when the journal
 * allows it, the review assistant. Everything shown comes through
 * `paperView`, the reviewer schema's allowlist (leak path 1).
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useParams } from 'next/navigation';
import PageHeader from '@/components/PageHeader';
import AssistantPanel from '@/components/reviewer/AssistantPanel';
import PaperViewer from '@/components/reviewer/PaperViewer';
import ReviewForm, { type ReviewFormHandle } from '@/components/reviewer/ReviewForm';
import { apiErrorMessage } from '@/lib/api';
import { type Paper, paperView, readOnly, reviewerStatus } from '@/lib/reviewer';
import { reviewerApi } from '@/lib/reviewer-api';
import { useDueLabel } from '@/i18n/hooks';

export default function ReviewPortalPage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations('reviews');
  const tc = useTranslations('common');
  const dueLabel = useDueLabel();
  const [paper, setPaper] = useState<Paper | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const form = useRef<ReviewFormHandle>(null);

  const load = useCallback(() => {
    reviewerApi.portal(id)
      .then((r) => {
        setPaper(paperView(r.data));
        setVersion((v) => v + 1);
      })
      .catch((err) => setError(apiErrorMessage(err, t('portal.notFound'))));
  }, [id, t]);

  useEffect(load, [load]);

  return (
    <div className="page-wide">
      <PageHeader
        className="mb-6"
        eyebrow={<Link href="/dashboard/reviews" className="hover:underline">{t('mine.title')}</Link>}
        title={paper?.title ?? t('portal.title')}
        description={paper && (
          <>
            {paper.journal_name} · {t('portal.you', { alias: paper.alias })} · {t(`status.${reviewerStatus(paper)}`)}
            {!readOnly(paper) && paper.due_at && <> · {dueLabel(paper.due_at)}</>}
          </>
        )}
      />
      {error && <p role="alert" className="notice notice-danger">{error}</p>}
      {!paper && !error && <p aria-busy="true" className="text-text-muted">{tc('loading')}</p>}

      {paper && (
        <div className="grid gap-8 xl:grid-cols-2">
          <div className="min-w-0 space-y-4 xl:sticky xl:top-4 xl:self-start">
            <PaperViewer file={paper.review_copy} />
          </div>

          <div className="min-w-0 space-y-8">
            <details className="text-sm">
              <summary className="cursor-pointer font-medium">{paper.review_guidelines ? t('portal.abstractAndGuidelines') : t('portal.abstract')}</summary>
              <div className="mt-3 space-y-3">
                <p className="whitespace-pre-line">{paper.abstract}</p>
                {paper.keywords.length > 0 && <p className="text-text-muted">{t('portal.keywords', { keywords: paper.keywords.join(', ') })}</p>}
                {paper.review_guidelines && (
                  <div>
                    <p className="label-base">{t('portal.guidelines')}</p>
                    <p className="whitespace-pre-line">{paper.review_guidelines}</p>
                  </div>
                )}
              </div>
            </details>

            {/* key: a fresh form after submit, from what the server stored */}
            <ReviewForm key={version} ref={form} paper={paper} onSubmitted={load} />

            {paper.assistant_offered && (
              <AssistantPanel assignmentId={paper.id} locked={readOnly(paper)}
                onCopy={(text) => form.current?.appendToComments(text)} />
            )}
          </div>
        </div>
      )}
    </div>
  );
}
