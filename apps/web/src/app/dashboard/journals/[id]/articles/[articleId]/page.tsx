'use client';

/**
 * Edit an article (SPEC-publishing R3, R5; task PB6): its metadata, its DOI
 * until it is registered, and withdrawal once it is published. The
 * manuscript it came from is never changed.
 */
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useLocale, useTranslations } from 'next-intl';
import { useParams } from 'next/navigation';
import PageHeader from '@/components/PageHeader';
import ArticleForm from '@/components/publishing/ArticleForm';
import DepositStatus from '@/components/publishing/DepositStatus';
import ReferencesAssist from '@/components/publishing/ReferencesAssist';
import TranslationBar from '@/components/publishing/TranslationBar';
import { apiErrorMessage, journalSettingsApi } from '@/lib/api';
import { languageName } from '@/components/journal-site/format';
import { type ArticleDetail, editableContributors, sourceKey } from '@/lib/publishing';
import { publishingApi } from '@/lib/publishing-api';

export default function ArticlePage() {
  const { id, articleId } = useParams<{ id: string; articleId: string }>();
  const t = useTranslations('publishing');
  const tc = useTranslations('common');
  const locale = useLocale();
  const [article, setArticle] = useState<ArticleDetail | null>(null);
  const [primary, setPrimary] = useState('en');
  const [others, setOthers] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [doi, setDoi] = useState('');
  const [doiError, setDoiError] = useState<string | null>(null);
  const [reason, setReason] = useState('');
  const [withdrawError, setWithdrawError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  const load = useCallback(() => {
    publishingApi.article(articleId)
      .then((r) => {
        setArticle(r.data);
        setDoi(r.data.doi ?? '');
        setVersion((v) => v + 1);
      })
      .catch((err) => setError(apiErrorMessage(err, t('articlePage.loadFailed'))));
  }, [articleId, t]);

  useEffect(load, [load]);
  useEffect(() => {
    journalSettingsApi.get(id)
      .then((r) => {
        setPrimary(r.data.primary_language ?? 'en');
        setOthers(r.data.other_languages ?? []);
      })
      .catch(() => undefined);
  }, [id]);

  const saveDoi = async () => {
    setDoiError(null);
    try {
      await publishingApi.setDoi(articleId, doi.trim() || null);
      load();
    } catch (err) {
      setDoiError(apiErrorMessage(err, t('articlePage.doiFailed')));
    }
  };

  const withdraw = async () => {
    setWithdrawError(null);
    try {
      await publishingApi.withdraw(articleId, reason.trim());
      setReason('');
      load();
    } catch (err) {
      setWithdrawError(apiErrorMessage(err, t('articlePage.withdrawFailed')));
    }
  };

  const title = article?.texts.find((t) => t.language === primary)?.title ?? article?.texts[0]?.title;

  return (
    <div className="page">
      <PageHeader
        className="mb-6"
        eyebrow={article && (
          <Link href={`/dashboard/journals/${id}/issues/${article.issue_id}`} className="hover:underline">{t('articlePage.back')}</Link>
        )}
        title={title || t('articlePage.title')}
        description={article && t('statusLine', { status: t(`articleStatus.${article.status}`), source: t(`source.${sourceKey(article.source)}`) })}
      />
      {error && <p role="alert" className="notice notice-danger">{error}</p>}
      {!article && !error && <p aria-busy="true" className="text-text-muted">{tc('loading')}</p>}

      {article && (
        <div className="space-y-10">
          {article.status === 'WITHDRAWN' && (
            <p className="notice notice-warning">{t('articlePage.withdrawn', { reason: article.withdrawn_reason ?? '' })}</p>
          )}
          {saved && <p role="status" className="notice">{t('articlePage.saved')}</p>}

          {others.length > 0 && (
            <section aria-labelledby="translations-heading" className="card space-y-3 p-5">
              <h2 id="translations-heading" className="font-display text-lg">{t('articlePage.translations')}</h2>
              <p className="text-sm text-text-muted">{t('articlePage.translationsHelp')}</p>
              <ul className="space-y-3">
                {others.map((tag) => (
                  <li key={tag} className="space-y-1">
                    <p className="font-medium">{languageName(tag, locale)}</p>
                    <TranslationBar
                      languageName={languageName(tag, locale)}
                      text={article.texts.find((t) => t.language === tag)}
                      canTranslate={article.status !== 'WITHDRAWN'}
                      onTranslate={() => publishingApi.translate(articleId, tag)}
                      onApprove={() => publishingApi.approveText(articleId, tag)}
                      onDone={load}
                    />
                  </li>
                ))}
              </ul>
            </section>
          )}

          <ArticleForm
            key={version}
            initial={{
              texts: article.texts,
              contributors: editableContributors(article.contributors),
              references: article.references,
              license_url: article.license_url,
              article_type: article.article_type,
              first_page: article.first_page,
              last_page: article.last_page,
              article_number: article.article_number,
            }}
            primaryLanguage={primary}
            submitLabel={t('articlePage.save')}
            busyLabel={t('articlePage.saving')}
            failure={t('articlePage.saveFailed')}
            onSubmit={async (fields) => {
              await publishingApi.edit(articleId, fields);
              setSaved(true);
              load();
            }}
          />

          {article.status !== 'WITHDRAWN' && (
            <ReferencesAssist articleId={articleId} references={article.references} onDone={load} />
          )}

          <section aria-labelledby="doi-heading" className="card space-y-3 p-5">
            <h2 id="doi-heading" className="font-display text-lg">{t('articlePage.doi')}</h2>
            {article.doi_registered ? (
              <p className="text-sm">
                <span className="font-mono">{article.doi}</span>
                <span className="text-text-muted">{t('articlePage.registered')}</span>
              </p>
            ) : (
              <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); saveDoi(); }}>
                <div>
                  <label htmlFor="doi" className="label-base">{t('articlePage.doi')}</label>
                  <input id="doi" className="input-base w-80 font-mono" placeholder="10.1234/abc.2026.1" value={doi}
                    onChange={(e) => setDoi(e.target.value)} />
                </div>
                <button type="submit" className="btn-secondary">{t('articlePage.saveDoi')}</button>
                {doiError && <p role="alert" className="w-full text-sm text-danger">{doiError}</p>}
              </form>
            )}
          </section>

          {article.status !== 'SCHEDULED' && (
            <section aria-labelledby="deposits-heading" className="card space-y-3 p-5">
              <h2 id="deposits-heading" className="font-display text-lg">{t('articlePage.deposits')}</h2>
              <DepositStatus articleId={articleId} />
            </section>
          )}

          {article.galleys.length > 0 && (
            <section aria-labelledby="galley-heading" className="space-y-2">
              <h2 id="galley-heading" className="font-display text-lg">{t('articlePage.galley')}</h2>
              <ul className="text-sm">
                {article.galleys.map((g) => <li key={g.file_id}>{g.original_filename}</li>)}
              </ul>
            </section>
          )}

          {article.status === 'PUBLISHED' && (
            <section aria-labelledby="withdraw-heading" className="card space-y-3 p-5">
              <h2 id="withdraw-heading" className="font-display text-lg">{t('articlePage.withdraw')}</h2>
              <p className="text-sm text-text-muted">{t('articlePage.withdrawHelp')}</p>
              <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); withdraw(); }}>
                <div>
                  <label htmlFor="reason" className="label-base">{t('articlePage.reason')}</label>
                  <textarea id="reason" className="input-base w-full font-sans" rows={3} value={reason} required
                    onChange={(e) => setReason(e.target.value)} />
                </div>
                <button type="submit" className="btn-secondary" disabled={!reason.trim()}>{t('articlePage.withdrawButton')}</button>
                {withdrawError && <p role="alert" className="text-sm text-danger">{withdrawError}</p>}
              </form>
            </section>
          )}
        </div>
      )}
    </div>
  );
}
