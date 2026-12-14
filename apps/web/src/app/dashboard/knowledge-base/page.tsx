'use client';

import { useTranslations } from 'next-intl';
import PageHeader from '@/components/PageHeader';
import KnowledgeBaseUploader from '@/components/KnowledgeBaseUploader';

/** The user's own documents the AI uses as context: any signed-in user, like AI providers. */
export default function KnowledgeBasePage() {
  const t = useTranslations('kb.page');
  return (
    <div className="page">
      <PageHeader eyebrow={t('eyebrow')} title={t('title')} description={t('description')} />
      <KnowledgeBaseUploader />
    </div>
  );
}
