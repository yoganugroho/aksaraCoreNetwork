'use client';

/**
 * Every review of a manuscript as the handling editor and the
 * editors-in-chief see it (SPEC-peer-review R5; task P8): the reviewer's
 * name, the recommendation, comments to the author, the confidential
 * comments (staff only, marked), the ratings, attachments, and whether the
 * review assistant was used.
 */
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useParams } from 'next/navigation';
import PageHeader from '@/components/PageHeader';
import { apiErrorMessage } from '@/lib/api';
import { type Review, ratings, sortReviews } from '@/lib/peer-review';
import { useDates, useRecommendationLabel } from '@/i18n/hooks';
import { peerReviewApi } from '@/lib/peer-review-api';
import { filesApi } from '@/lib/submissions-api';

export default function ReviewsPage() {
  const { day } = useDates();
  const { id } = useParams<{ id: string }>();
  const t = useTranslations('peerReview');
  const tc = useTranslations('common');
  const recommendationLabel = useRecommendationLabel();
  const [reviews, setReviews] = useState<Review[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    peerReviewApi.reviews(id)
      .then((r) => setReviews(sortReviews(r.data)))
      .catch((err) => setError(apiErrorMessage(err, t('reviews.loadFailed'), t('reviews.forbidden'))));
  }, [id, t]);

  const download = async (fileId: string) => {
    try {
      const { data } = await filesApi.downloadLink(fileId);
      window.open(filesApi.absolute(data.url), '_blank', 'noopener');
    } catch (err) {
      setError(apiErrorMessage(err, t('reviews.fileFailed')));
    }
  };

  return (
    <div className="page">
      <PageHeader
        className="mb-6"
        eyebrow={<Link href={`/dashboard/manuscripts/${id}/review-rounds`} className="hover:underline">{t('rounds.title')}</Link>}
        title={t('reviews.title')}
        description={t('reviews.description')}
      />
      {error && <p role="alert" className="notice notice-danger">{error}</p>}
      {!reviews && !error && <p aria-busy="true" className="text-text-muted">{tc('loading')}</p>}
      {reviews && reviews.length === 0 && <p className="text-text-muted">{t('reviews.empty')}</p>}

      <div className="space-y-6">
        {reviews?.map((r) => (
          <article key={r.assignment_id} className="card space-y-4 p-5" aria-labelledby={`review-${r.assignment_id}`}>
            <header className="flex flex-wrap items-baseline justify-between gap-2">
              <div>
                <h2 id={`review-${r.assignment_id}`} className="font-medium">
                  {r.reviewer_name}
                  {r.alias && <span className="text-text-muted font-normal"> · {r.alias}</span>}
                </h2>
                <p className="text-sm text-text-muted">
                  {t('reviews.round', { email: r.reviewer_email, number: r.round_number })}
                  {r.submitted_at
                    ? t('reviews.submitted', { date: day(r.submitted_at) })
                    : t('reviews.notSubmitted', { status: t.has(`status.${r.status}`) ? t(`status.${r.status}`) : r.status })}
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <span className="badge badge-info">{recommendationLabel(r.recommendation)}</span>
                {r.assistant_used && <span className="badge badge-warning">{t('reviews.assistantUsed')}</span>}
              </div>
            </header>

            {ratings(r.answers).length > 0 && (
              <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-sm sm:grid-cols-4">
                {ratings(r.answers).map((q) => (
                  <div key={q.id}>
                    <dt className="text-text-muted">{t(`questions.${q.id}`)}</dt>
                    <dd>{t('score', { score: q.score })}</dd>
                  </div>
                ))}
              </dl>
            )}

            <section>
              <h3 className="label-base">{t('reviews.toAuthor')}</h3>
              <p className="whitespace-pre-line text-sm">{r.comments_to_author || <span className="text-text-muted">{t('none')}</span>}</p>
            </section>

            {r.confidential_comments && (
              <section className="notice notice-warning">
                <h3 className="label-base">{t('reviews.confidential')}</h3>
                <p className="whitespace-pre-line text-sm">{r.confidential_comments}</p>
              </section>
            )}

            {r.attachments.length > 0 && (
              <section>
                <h3 className="label-base">{t('reviews.attachments')}</h3>
                <ul className="text-sm space-y-1">
                  {r.attachments.map((f) => (
                    <li key={f.id}>
                      <button type="button" className="link" onClick={() => download(f.id)}>{f.original_filename}</button>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </article>
        ))}
      </div>
    </div>
  );
}
