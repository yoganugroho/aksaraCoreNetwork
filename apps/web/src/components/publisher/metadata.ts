import type { Metadata } from 'next';
import { getTranslations } from 'next-intl/server';
import { getPublisher } from '@/lib/server-api';
import { clip } from '@/components/journal-site/format';
import { assetSrc } from '@/components/journal-site/links';

/** Title and description for the portal, at /journals and when it is the home page. */
export async function portalMetadata(): Promise<Metadata> {
  const publisher = await getPublisher();
  const t = await getTranslations('publisher.portal');
  const name = publisher?.name || t('defaultName');
  const description = clip(publisher?.about || t('metaDescription', { name }));
  const cover = publisher?.cover;
  const images = cover ? [{ url: assetSrc(cover.url), width: cover.width, height: cover.height }] : undefined;
  return { title: name, description, openGraph: { title: name, description, type: 'website', images } };
}
