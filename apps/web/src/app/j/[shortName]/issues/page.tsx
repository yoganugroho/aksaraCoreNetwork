import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';
import { getTranslations } from 'next-intl/server';
import SiteShell from '@/components/journal-site/SiteShell';
import { issueText } from '@/components/journal-site/format';
import { getPublicIssues, getPublicJournal } from '@/lib/server-api';

/** The journal's archive (SPEC-publishing R7; task PB7): every published issue, newest first. */
type Props = { params: Promise<{ shortName: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const journal = await getPublicJournal((await params).shortName);
  const t = await getTranslations('site');
  return { title: journal ? t('issue.archiveTitle', { journal: journal.name }) : t('journalNotFound') };
}

export default async function Page({ params }: Props) {
  const { shortName } = await params;
  const [journal, issues] = await Promise.all([getPublicJournal(shortName), getPublicIssues(shortName)]);
  if (!journal || !issues) notFound();
  const t = await getTranslations('site');
  const base = `/j/${journal.short_name}`;
  return (
    <SiteShell journal={journal} homeHref={base}>
      <div className="mx-auto max-w-3xl space-y-6 px-4 py-10 sm:px-8">
        <h1 className="font-display text-3xl">{t('nav.archive')}</h1>
        {issues.length === 0 ? (
          <p className="text-text-muted">{t('issue.none')}</p>
        ) : (
          <ul className="divide-y divide-border-subtle">
            {issues.map((i) => (
              <li key={i.id} className="py-3">
                <Link className="link text-lg" href={`${base}/issues/${i.id}`}>{issueText(i, t)}</Link>
                <span className="text-sm text-text-muted">
                  {' '}· {t('issue.articles', { count: i.article_count })}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </SiteShell>
  );
}
