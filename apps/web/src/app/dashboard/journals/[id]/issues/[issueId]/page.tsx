'use client';

/**
 * One issue (SPEC-publishing R1, R2, R4; task PB6): its articles in order,
 * what each still needs before publishing, and publishing it as a whole.
 * While it is a draft: schedule signed-off papers from production, enter a
 * back-catalogue article by hand, reorder, unschedule.
 */
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useParams } from 'next/navigation';
import PageHeader from '@/components/PageHeader';
import DepositStatus from '@/components/publishing/DepositStatus';
import { apiErrorMessage } from '@/lib/api';
import type { ProductionQueueRow } from '@/lib/production';
import { productionApi } from '@/lib/production-api';
import {
  type IssueDetail,
  type PublishCheck,
  isImported,
  issueLabel,
  move,
  readyToSchedule,
  sourceKey,
} from '@/lib/publishing';
import { publishingApi } from '@/lib/publishing-api';

export default function IssuePage() {
  const { id, issueId } = useParams<{ id: string; issueId: string }>();
  const t = useTranslations('publishing');
  const tc = useTranslations('common');
  const [issue, setIssue] = useState<IssueDetail | null>(null);
  const [check, setCheck] = useState<PublishCheck | null>(null);
  const [ready, setReady] = useState<ProductionQueueRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState<string | null>(null);

  const load = useCallback(() => {
    publishingApi.issue(issueId)
      .then((r) => {
        setIssue(r.data);
        if (r.data.status === 'DRAFT') {
          publishingApi.check(issueId).then((c) => setCheck(c.data)).catch(() => setCheck(null));
          productionApi.queue(id).then((q) => setReady(readyToSchedule(q.data.items))).catch(() => setReady([]));
        } else {
          setCheck(null);
          setReady([]);
        }
      })
      .catch((err) => setError(apiErrorMessage(err, t('issuePage.loadFailed'), t('denied'))));
  }, [id, issueId, t]);

  useEffect(load, [load]);

  const act = async (fn: () => Promise<unknown>, failure: string) => {
    setBusy(true);
    setActionError(null);
    try {
      await fn();
      setConfirming(null);
      load();
    } catch (err) {
      setActionError(apiErrorMessage(err, failure));
    } finally {
      setBusy(false);
    }
  };

  const draft = issue?.status === 'DRAFT';
  const missing = (articleId: string) => check?.articles.find((a) => a.article_id === articleId)?.missing ?? [];
  const ids = issue?.articles.map((a) => a.id) ?? [];

  return (
    <div className="page">
      <PageHeader
        className="mb-6"
        eyebrow={<Link href={`/dashboard/journals/${id}/issues`} className="hover:underline">{t('issuePage.back')}</Link>}
        title={issue ? issueLabel(issue, t) : t('issuePage.title')}
        description={issue && (draft ? t('issuePage.draft') : t('issuePage.published'))}
        actions={draft && (
          <Link href={`/dashboard/journals/${id}/issues/${issueId}/new-article`} className="btn-secondary">
            {t('issuePage.enterByHand')}
          </Link>
        )}
      />
      {error && <p role="alert" className="notice notice-danger">{error}</p>}
      {actionError && <p role="alert" className="notice notice-danger">{actionError}</p>}
      {!issue && !error && <p aria-busy="true" className="text-text-muted">{tc('loading')}</p>}

      {issue && (
        <div className="space-y-10">
          <section aria-labelledby="articles-heading" className="space-y-3">
            <h2 id="articles-heading" className="font-display text-lg">{t('issuePage.articles')}</h2>
            {issue.articles.length === 0 && <p className="text-sm text-text-muted">{t('issuePage.noArticles')}</p>}
            <ol className="space-y-2">
              {issue.articles.map((a, i) => {
                const needs = draft ? missing(a.id).map((m) => (t.has(`check.${m}`) ? t(`check.${m}`) : m)) : [];
                return (
                  <li key={a.id} className="card flex flex-wrap items-start gap-3 p-4">
                    <div className="min-w-0 flex-1 space-y-1">
                      <Link href={`/dashboard/journals/${id}/articles/${a.id}`} className="font-medium hover:underline">
                        {a.title || t('untitled')}
                      </Link>
                      <p className="text-sm text-text-muted">
                        {t('statusLine', { status: t(`articleStatus.${a.status}`), source: t(`source.${sourceKey(a.source)}`) })}
                        {isImported(a.source) && !a.has_galley && <> · {t('issuePage.noPdf')}</>}
                      </p>
                      {needs.length > 0 && <p className="text-sm text-danger">{t('issuePage.needs', { items: needs.join('; ') })}</p>}
                      {a.status !== 'SCHEDULED' && <DepositStatus articleId={a.id} compact />}
                    </div>
                    {isImported(a.source) && (
                      <label className={`btn-secondary cursor-pointer ${busy ? 'pointer-events-none opacity-60' : ''}`}>
                        {a.has_galley ? t('issuePage.replacePdf') : t('issuePage.uploadPdf')}
                        <input type="file" accept=".pdf,application/pdf" className="sr-only" disabled={busy}
                          aria-label={t('issuePage.uploadPdfFor', { title: a.title ?? t('issuePage.article') })}
                          onChange={(e) => {
                            const f = e.target.files?.[0];
                            e.target.value = '';
                            if (f) act(() => publishingApi.attachGalley(a.id, f), t('issuePage.uploadFailed'));
                          }} />
                      </label>
                    )}
                    {draft && (
                      <div className="flex flex-wrap gap-2">
                        <button type="button" className="btn-secondary" aria-label={t('issuePage.moveUp', { title: a.title ?? t('issuePage.article') })}
                          disabled={busy || i === 0}
                          onClick={() => act(() => publishingApi.reorder(issueId, move(ids, i, -1)), t('issuePage.orderFailed'))}>
                          {t('issuePage.up')}
                        </button>
                        <button type="button" className="btn-secondary" aria-label={t('issuePage.moveDown', { title: a.title ?? t('issuePage.article') })}
                          disabled={busy || i === ids.length - 1}
                          onClick={() => act(() => publishingApi.reorder(issueId, move(ids, i, 1)), t('issuePage.orderFailed'))}>
                          {t('issuePage.down')}
                        </button>
                        {confirming === a.id ? (
                          <>
                            <button type="button" className="btn-primary" disabled={busy}
                              onClick={() => act(() => publishingApi.unschedule(a.id), t('issuePage.unscheduleFailed'))}>
                              {a.source === 'EDITORIAL' ? t('issuePage.backToProduction') : t('issuePage.removeIt')}
                            </button>
                            <button type="button" className="btn-secondary" onClick={() => setConfirming(null)}>{t('issuePage.keep')}</button>
                          </>
                        ) : (
                          <button type="button" className="btn-secondary" onClick={() => setConfirming(a.id)}>{t('issuePage.unschedule')}</button>
                        )}
                      </div>
                    )}
                  </li>
                );
              })}
            </ol>
          </section>

          {draft && (
            <section aria-labelledby="schedule-heading" className="space-y-3">
              <h2 id="schedule-heading" className="font-display text-lg">{t('issuePage.ready')}</h2>
              {ready.length === 0 ? (
                <p className="text-sm text-text-muted">{t('issuePage.noneReady')}</p>
              ) : (
                <ul className="space-y-2">
                  {ready.map((r) => (
                    <li key={r.id} className="card flex flex-wrap items-center gap-3 p-4">
                      <span className="font-mono text-sm">{r.display_number ?? '—'}</span>
                      <span className="min-w-0 flex-1">{r.title || t('untitled')}</span>
                      <button type="button" className="btn-primary" disabled={busy}
                        onClick={() => act(() => publishingApi.schedule(issueId, r.id), t('issuePage.scheduleFailed'))}>
                        {t('issuePage.scheduleHere')}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}

          {draft && (
            <section aria-labelledby="publish-heading" className="card overflow-hidden">
              <div className="space-y-3 p-5 sm:p-6">
                <h2 id="publish-heading" className="font-display text-lg">{t('issuePage.publish')}</h2>
                <p className="text-sm text-text-muted">{t('issuePage.publishIntro')}</p>
                <ul className="list-disc space-y-1 pl-5 text-sm text-text-muted marker:text-text-subtle">
                  <li>{t('issuePage.needTitle')}</li>
                  <li>{t('issuePage.needContributor')}</li>
                  <li>{t('issuePage.needLicense')}</li>
                  <li>{t('issuePage.needGalley')}</li>
                  <li>{t('issuePage.needTranslation')}</li>
                </ul>
              </div>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-border-subtle bg-surface-sunken px-5 py-4 sm:px-6">
                <button type="button" className="btn-primary" disabled={busy || !check?.ready}
                  onClick={() => act(() => publishingApi.publish(issueId), t('issuePage.publishFailed'))}>
                  {busy ? t('issuePage.publishing') : t('issuePage.publishIssue')}
                </button>
                {issue.articles.length === 0 ? (
                  <p className="text-sm text-text-muted">{t('issuePage.scheduleFirst')}</p>
                ) : check && !check.ready ? (
                  <p className="text-sm text-text-muted">{t('issuePage.stillNeed')}</p>
                ) : null}
              </div>
            </section>
          )}
        </div>
      )}
    </div>
  );
}
