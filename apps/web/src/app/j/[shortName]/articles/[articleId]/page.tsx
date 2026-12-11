import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';
import { getFormatter, getTranslations } from 'next-intl/server';
import { dateFormatters } from '@/i18n/dates';
import SiteShell from '@/components/journal-site/SiteShell';
import { citationTags, dublinCoreTags, jsonLd, primaryText, safeJsonLd } from '@/lib/article-meta';
import { issueText } from '@/components/journal-site/format';
import { getPublicArticle, getPublicJournal } from '@/lib/server-api';

/**
 * A published article (SPEC-publishing R7; task PB7): server-rendered, with
 * the scholarly tags Google Scholar and harvesters read, and a tombstone once
 * withdrawn. The canonical URL is on the platform host, also for a journal
 * with its own domain (decision 4).
 *
 * The citation and Dublin Core tags are rendered as <meta> elements in
 * order (each author before their institutions), which `generateMetadata`'s
 * `other` can't keep; React puts them in the document head.
 */
type Props = { params: Promise<{ shortName: string; articleId: string }> };

async function load(params: Props['params']) {
  const { shortName, articleId } = await params;
  const [journal, result] = await Promise.all([getPublicJournal(shortName), getPublicArticle(shortName, articleId)]);
  return { journal, result };
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { journal, result } = await load(params);
  const t = await getTranslations('site.article');
  if (!journal || !result) return { title: t('notFound') };
  if (result.kind === 'withdrawn') {
    return { title: t('withdrawnMetaTitle', { title: result.tombstone.title ?? t('withdrawnFallback'), journal: journal.name }) };
  }
  const a = result.article;
  const text = primaryText(a, journal.primary_language);
  return {
    title: t('metaTitle', { title: text?.title ?? t('titleFallback'), journal: journal.name }),
    description: text?.abstract?.slice(0, 300) ?? undefined,
    alternates: { canonical: a.url },
    openGraph: { title: text?.title ?? undefined, description: text?.abstract?.slice(0, 300), type: 'article', url: a.url },
  };
}

export default async function Page({ params }: Props) {
  const { journal, result } = await load(params);
  if (!journal || !result) notFound();
  const base = `/j/${journal.short_name}`;
  const tr = await getTranslations('site');
  const { longDay } = dateFormatters(await getFormatter());

  if (result.kind === 'withdrawn') {
    const t = result.tombstone;
    return (
      <SiteShell journal={journal} homeHref={base}>
        <article className="mx-auto max-w-3xl space-y-4 px-4 py-10 sm:px-8">
          <p className="notice notice-warning">{tr('article.withdrawnOn', { date: longDay(t.withdrawn_at) })}</p>
          <h1 className="font-display text-3xl">{t.title}</h1>
          <p>{t.authors.join(', ')}</p>
          <p className="text-sm text-text-muted">
            {issueText(t.issue, tr)} · {tr('article.published', { date: longDay(t.published_at) })}
            {t.doi && <> · <a className="link" href={`https://doi.org/${t.doi}`}>https://doi.org/{t.doi}</a></>}
          </p>
          {t.withdrawn_reason && (
            <section aria-labelledby="reason">
              <h2 id="reason" className="font-display text-lg">{tr('article.reason')}</h2>
              <p className="whitespace-pre-line">{t.withdrawn_reason}</p>
            </section>
          )}
        </article>
      </SiteShell>
    );
  }

  const a = result.article;
  const primary = journal.primary_language;
  const text = primaryText(a, primary);
  const others = a.texts.filter((t) => t !== text);
  const tags = [...citationTags(a, primary), ...dublinCoreTags(a, primary)];

  return (
    <SiteShell journal={journal} homeHref={base}>
      {tags.map(([name, content], i) => (
        <meta key={i} name={name} content={content} />
      ))}
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: safeJsonLd(jsonLd(a, primary)) }} />

      <article className="mx-auto max-w-3xl space-y-6 px-4 py-10 sm:px-8">
        <p className="text-sm">
          <Link className="link" href={`${base}/issues/${a.issue.id}`}>{issueText(a.issue, tr)}</Link>
          {a.article_type && <span className="text-text-muted"> · {a.article_type}</span>}
        </p>
        <h1 className="font-display text-3xl" lang={text?.language}>{text?.title}</h1>

        <ul className="space-y-1">
          {a.contributors.map((c, i) => (
            <li key={i}>
              <span className="font-medium">{c.display_name}</span>
              {c.is_corresponding && <span className="text-sm text-text-muted">{tr('article.corresponding')}</span>}
              {c.orcid && (
                <> · <a className="link text-sm" href={c.orcid}>{c.orcid.replace('https://', '')}</a></>
              )}
              {c.affiliations.length > 0 && (
                <span className="block text-sm text-text-muted">{c.affiliations.map((x) => x.name).join('; ')}</span>
              )}
            </li>
          ))}
        </ul>

        <p className="flex flex-wrap gap-3">
          <a className="btn-primary" href={a.pdf_url}>{tr('article.pdf')}</a>
          {a.doi_url && <a className="btn-secondary" href={a.doi_url}>{a.doi_url}</a>}
        </p>

        {text?.abstract && (
          <section aria-labelledby="abstract" lang={text.language}>
            <h2 id="abstract" className="font-display text-lg">{tr('article.abstract')}</h2>
            <p className="whitespace-pre-line">{text.abstract}</p>
            {text.keywords.length > 0 && (
              <p className="mt-2 text-sm"><span className="font-medium">{tr('article.keywords')}</span> {text.keywords.join(', ')}</p>
            )}
          </section>
        )}

        {others.map((t) => (
          <section key={t.language} aria-labelledby={`abstract-${t.language}`} lang={t.language}>
            <h2 id={`abstract-${t.language}`} className="font-display text-lg">{t.title}</h2>
            {t.machine_translated && (
              <p className="text-sm text-text-muted">{tr('article.machineTranslated')}</p>
            )}
            {t.abstract && <p className="whitespace-pre-line">{t.abstract}</p>}
            {t.keywords.length > 0 && <p className="mt-2 text-sm">{t.keywords.join(', ')}</p>}
          </section>
        ))}

        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          <dt className="text-text-muted">{tr('article.publishedLabel')}</dt>
          <dd>{longDay(a.published_at)}</dd>
          {a.license_url && (
            <>
              <dt className="text-text-muted">{tr('article.license')}</dt>
              <dd><a className="link" href={a.license_url}>{a.license_url}</a></dd>
            </>
          )}
        </dl>

        {a.references.length > 0 && (
          <section aria-labelledby="references">
            <h2 id="references" className="font-display text-lg">{tr('article.references')}</h2>
            <ol className="list-decimal space-y-1 pl-6 text-sm">
              {a.references.map((r, i) => (
                <li key={i}>
                  {r.raw}
                  {r.doi && <> <a className="link" href={`https://doi.org/${r.doi}`}>https://doi.org/{r.doi}</a></>}
                </li>
              ))}
            </ol>
          </section>
        )}
      </article>
    </SiteShell>
  );
}
