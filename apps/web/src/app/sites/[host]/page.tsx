import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { getTranslations } from 'next-intl/server';
import { getPublicIssues, getPublicJournalByDomain } from '@/lib/server-api';
import PublicJournalPage from '@/components/journal-site/PublicJournalPage';
import { summary } from '@/components/journal-site/format';

// Reached through src/proxy.ts: "/" on a journal's own domain rewrites here.
type Props = { params: Promise<{ host: string }> };

async function load(params: Props['params']) {
  return getPublicJournalByDomain(decodeURIComponent((await params).host));
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const journal = await load(params);
  const t = await getTranslations('site');
  if (!journal) return { title: t('journalNotFound') };
  const description = summary(journal, t('summaryFallback', { journal: journal.name }));
  return {
    title: journal.name,
    description,
    openGraph: { title: journal.name, description, type: 'website' },
    alternates: { canonical: `https://${journal.custom_domain}/` },
  };
}

export default async function Page({ params }: Props) {
  const journal = await load(params);
  if (!journal) notFound();
  const issues = (await getPublicIssues(journal.short_name)) ?? [];
  return <PublicJournalPage journal={journal} homeHref="/" issues={issues} />;
}
