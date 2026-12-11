import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { getTranslations } from 'next-intl/server';
import { getPublicJournal, getPublicIssues } from '@/lib/server-api';
import PublicJournalPage from '@/components/journal-site/PublicJournalPage';
import { summary } from '@/components/journal-site/format';

type Props = { params: Promise<{ shortName: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const journal = await getPublicJournal((await params).shortName);
  const t = await getTranslations('site');
  if (!journal) return { title: t('journalNotFound') };
  const description = summary(journal, t('summaryFallback', { journal: journal.name }));
  return {
    title: journal.name,
    description,
    openGraph: { title: journal.name, description, type: 'website' },
    // One address for search engines when the journal has its own domain.
    alternates: journal.custom_domain ? { canonical: `https://${journal.custom_domain}/` } : undefined,
  };
}

export default async function Page({ params }: Props) {
  const journal = await getPublicJournal((await params).shortName);
  if (!journal) notFound();
  const issues = (await getPublicIssues(journal.short_name)) ?? [];
  return <PublicJournalPage journal={journal} homeHref={`/j/${journal.short_name}`} issues={issues} />;
}
