import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';
import { getTranslations } from 'next-intl/server';
import SiteShell from '@/components/journal-site/SiteShell';
import { issueText } from '@/components/journal-site/format';
import { type TocArticle, getPublicJournal, getPublicToc } from '@/lib/server-api';

/** An issue's table of contents (SPEC-publishing R7; task PB7), in the editors' order. */
type Props = { params: Promise<{ shortName: string; issueId: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { shortName, issueId } = await params;
  const [journal, toc] = await Promise.all([getPublicJournal(shortName), getPublicToc(shortName, issueId)]);
  const t = await getTranslations('site');
  return { title: journal && toc ? t('issue.metaTitle', { issue: issueText(toc, t), journal: journal.name }) : t('issue.notFound') };
}

function pages(a: TocArticle, t: (key: string, values?: Record<string, string>) => string): string | null {
  if (a.article_number) return a.article_number;
  if (a.first_page) return a.last_page ? t('issue.pages', { first: a.first_page, last: a.last_page }) : t('issue.page', { first: a.first_page });
  return null;
}

export default async function Page({ params }: Props) {
  const { shortName, issueId } = await params;
  const [journal, toc] = await Promise.all([getPublicJournal(shortName), getPublicToc(shortName, issueId)]);
  if (!journal || !toc) notFound();
  const t = await getTranslations('site');
  const base = `/j/${journal.short_name}`;
  return (
    <SiteShell journal={journal} homeHref={base}>
      <div className="mx-auto max-w-3xl space-y-6 px-4 py-10 sm:px-8">
        <p className="text-sm"><Link className="link" href={`${base}/issues`}>{t('nav.archive')}</Link></p>
        <h1 className="font-display text-3xl">{issueText(toc, t)}</h1>
        <ol className="divide-y divide-border-subtle">
          {toc.articles.map((a) => (
            <li key={a.id} className="space-y-1 py-4">
              {a.article_type && <p className="text-xs uppercase tracking-wide text-text-muted">{a.article_type}</p>}
              <Link className="link text-lg" href={`${base}/articles/${a.id}`}>{a.title || t('issue.untitled')}</Link>
              {a.status === 'WITHDRAWN' && <span className="text-sm text-text-muted">{t('issue.withdrawn')}</span>}
              <p className="text-sm">{a.authors.join(', ')}</p>
              <p className="text-sm text-text-muted">
                {[pages(a, t), a.doi && `https://doi.org/${a.doi}`].filter(Boolean).join(' · ')}
              </p>
            </li>
          ))}
        </ol>
      </div>
    </SiteShell>
  );
}
