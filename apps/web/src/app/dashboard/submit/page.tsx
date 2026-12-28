import PageHeader from '@/components/PageHeader';
import JournalSubmitStart from '@/components/submission/JournalSubmitStart';
import JournalPicker from '@/components/submission/JournalPicker';
import { getTranslations } from 'next-intl/server';
import { siteName } from '@/lib/site-host';

export async function generateMetadata() {
  const t = await getTranslations('meta');
  return { title: t('submit', { site: siteName(process.env.NEXT_PUBLIC_APP_URL) }) };
}

export default async function SubmitPage({
  searchParams,
}: {
  searchParams: Promise<{ [key: string]: string | string[] | undefined }>;
}) {
  const journal = (await searchParams).journal;
  const shortName = typeof journal === 'string' && journal ? journal : null;
  const t = await getTranslations('submissions.submitPage');
  return (
    <div className="page">
      <PageHeader
        className="mb-8"
        eyebrow={t('eyebrow')}
        title={t('title')}
        description={shortName ? t('toJournal') : t('choose')}
      />

      {shortName ? (
        <JournalSubmitStart shortName={shortName} />
      ) : (
        <JournalPicker />
      )}
    </div>
  );
}
