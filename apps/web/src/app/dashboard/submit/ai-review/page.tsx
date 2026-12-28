import { Suspense } from 'react';
import PageHeader from '@/components/PageHeader';
import ManuscriptWizard from '@/components/ManuscriptWizard';
import { getTranslations } from 'next-intl/server';
import { siteName } from '@/lib/site-host';

export async function generateMetadata() {
  const t = await getTranslations('meta');
  return { title: t('submit', { site: siteName(process.env.NEXT_PUBLIC_APP_URL) }) };
}

/** The optional AI pre-review of a personal draft; needs an AI provider key. */
export default async function AiReviewPage() {
  const t = await getTranslations('submissions.submitPage');
  return (
    <div className="page">
      <PageHeader className="mb-8" eyebrow={t('eyebrow')} title={t('aiTitle')} description={t('personal')} />
      <Suspense fallback={null}>
        <ManuscriptWizard />
      </Suspense>
    </div>
  );
}
