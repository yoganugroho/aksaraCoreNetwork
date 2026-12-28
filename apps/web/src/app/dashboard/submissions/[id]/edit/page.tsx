import { Suspense } from 'react';
import { getTranslations } from 'next-intl/server';
import { siteName } from '@/lib/site-host';
import SubmissionWizard from '@/components/submission/SubmissionWizard';

export async function generateMetadata() {
  const t = await getTranslations('meta');
  return { title: t('submission', { site: siteName(process.env.NEXT_PUBLIC_APP_URL) }) };
}

export default async function EditSubmissionPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    // The wizard reads ?step= with useSearchParams
    <Suspense fallback={null}>
      <SubmissionWizard id={id} />
    </Suspense>
  );
}
