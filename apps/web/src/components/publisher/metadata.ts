import type { Metadata } from 'next';
import { getTranslations } from 'next-intl/server';
import { getPublisher } from '@/lib/server-api';

/** Title and description for the portal, at /journals and when it is the home page. */
export async function portalMetadata(): Promise<Metadata> {
  const publisher = await getPublisher();
  const t = await getTranslations('publisher.portal');
  const name = publisher?.name || t('defaultName');
  const description = publisher?.about || t('metaDescription', { name });
  return { title: name, description, openGraph: { title: name, description, type: 'website' } };
}
