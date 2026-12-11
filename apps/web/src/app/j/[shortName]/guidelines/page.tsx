import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { getTranslations } from 'next-intl/server';
import { getPublicJournal } from '@/lib/server-api';
import GuidelinesPage from '@/components/journal-site/GuidelinesPage';

type Props = { params: Promise<{ shortName: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const journal = await getPublicJournal((await params).shortName);
  const t = await getTranslations('site');
  if (!journal?.author_guidelines) return { title: t('guidelines.notFound') };
  const title = `Author guidelines · ${journal.name}`;
  return {
    title,
    openGraph: { title, type: 'website' },
    alternates: journal.custom_domain ? { canonical: `https://${journal.custom_domain}/guidelines` } : undefined,
  };
}

export default async function Page({ params }: Props) {
  const journal = await getPublicJournal((await params).shortName);
  if (!journal?.author_guidelines) notFound();
  return <GuidelinesPage journal={journal} homeHref={`/j/${journal.short_name}`} />;
}
