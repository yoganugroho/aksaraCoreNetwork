import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { getTranslations } from 'next-intl/server';
import { getPublicJournalByDomain } from '@/lib/server-api';
import GuidelinesPage from '@/components/journal-site/GuidelinesPage';

// Reached through src/proxy.ts: "/guidelines" on a journal's own domain rewrites here.
type Props = { params: Promise<{ host: string }> };

async function load(params: Props['params']) {
  return getPublicJournalByDomain(decodeURIComponent((await params).host));
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const journal = await load(params);
  const t = await getTranslations('site');
  if (!journal?.author_guidelines) return { title: t('guidelines.notFound') };
  const title = `Author guidelines · ${journal.name}`;
  return {
    title,
    openGraph: { title, type: 'website' },
    alternates: { canonical: `https://${journal.custom_domain}/guidelines` },
  };
}

export default async function Page({ params }: Props) {
  const journal = await load(params);
  if (!journal?.author_guidelines) notFound();
  return <GuidelinesPage journal={journal} homeHref="/" />;
}
