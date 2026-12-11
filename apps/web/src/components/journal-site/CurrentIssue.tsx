import Link from 'next/link';
import { useTranslations } from 'next-intl';
import type { PublicIssueRow } from '@/lib/server-api';
import { issueText } from './format';
import { platformHref } from './links';

/**
 * The newest published issue and a link to all of them (SPEC-publishing R7),
 * so every article is within two clicks of the journal's homepage. Article
 * pages live on the platform host, also for a journal on its own domain.
 */
export default function CurrentIssue({ shortName, issues }: { shortName: string; issues: PublicIssueRow[] }) {
  const t = useTranslations('site');
  const [current] = issues;
  if (!current) return null;
  const base = `/j/${shortName}`;
  return (
    <section id="current-issue" aria-labelledby="current-issue-heading" className="py-8">
      <h2 id="current-issue-heading" className="font-display text-xl">{t('nav.currentIssue')}</h2>
      <p className="mt-2">
        <Link className="link" href={platformHref(`${base}/issues/${current.id}`)}>{issueText(current, t)}</Link>
        <span className="text-text-muted">
          {' '}· {t('issue.articles', { count: current.article_count })}
        </span>
      </p>
      <p className="mt-1 text-sm">
        <Link className="link" href={platformHref(`${base}/issues`)}>{t('issue.all')}</Link>
      </p>
    </section>
  );
}
