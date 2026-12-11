'use client';

/**
 * The decision letters on the author's manuscript page (SPEC-decisions R6;
 * task D7): each sent letter, newest first, with the reviewers' comments by
 * alias and the files it released. Nothing shows until a decision is sent.
 */
import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import type { AuthorDecision } from '@/lib/decisions';
import { useDates, useDecisionTypeLabel } from '@/i18n/hooks';
import { decisionsApi } from '@/lib/decisions-api';
import { filesApi } from '@/lib/submissions-api';

export default function AuthorDecisions({ manuscriptId }: { manuscriptId: string }) {
  const { day } = useDates();
  const t = useTranslations('decisions');
  const typeLabel = useDecisionTypeLabel();
  const [decisions, setDecisions] = useState<AuthorDecision[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    decisionsApi.forAuthor(manuscriptId)
      .then((r) => setDecisions([...r.data].reverse()))
      .catch((err) => setError(apiErrorMessage(err, t('author.loadFailed'))));
  }, [manuscriptId, t]);

  const download = async (fileId: string) => {
    try {
      const { data } = await filesApi.downloadLink(fileId);
      window.open(filesApi.absolute(data.url), '_blank', 'noopener');
    } catch (err) {
      setError(apiErrorMessage(err, t('fileFailed')));
    }
  };

  if (decisions.length === 0 && !error) return null;

  return (
    <section aria-labelledby="decisions-heading" className="space-y-4">
      <h2 id="decisions-heading" className="font-display text-lg">{t('author.title')}</h2>
      {error && <p role="alert" className="notice notice-danger">{error}</p>}
      {decisions.map((d, i) => (
        <article key={d.id} className="card space-y-3 p-5" aria-labelledby={`decision-${d.id}`}>
          <header>
            <h3 id={`decision-${d.id}`} className="font-medium">{typeLabel(d.type)}</h3>
            <p className="text-sm text-text-muted">
              {t('author.version', { number: d.version_number })}
              {d.sent_at && <> · {day(d.sent_at)}</>}
              {d.revision_due_on && i === 0 && t('author.revisionDue', { date: day(d.revision_due_on) })}
            </p>
          </header>
          <p className="whitespace-pre-line text-sm">{d.letter_text}</p>
          {d.reviews.length > 0 && (
            <details>
              <summary className="cursor-pointer text-sm">{t('author.comments', { count: d.reviews.length })}</summary>
              <div className="mt-2 space-y-3 text-sm">
                {d.reviews.map((r) => (
                  <section key={r.alias}>
                    <h4 className="label-base">{r.alias}</h4>
                    <p className="whitespace-pre-line">{r.comments_to_author || <span className="text-text-muted">{t('author.noComments')}</span>}</p>
                  </section>
                ))}
              </div>
            </details>
          )}
          {d.attachments.length > 0 && (
            <section>
              <h4 className="label-base">{t('attachments')}</h4>
              <ul className="text-sm space-y-1">
                {d.attachments.map((f) => (
                  <li key={f.id}>
                    <button type="button" className="link" onClick={() => download(f.id)}>{f.filename}</button>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </article>
      ))}
    </section>
  );
}
