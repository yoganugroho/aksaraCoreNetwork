import type { Metadata } from 'next';
import { getPublisher } from '@/lib/server-api';
import PublisherPortal from '@/components/publisher/PublisherPortal';
import { portalMetadata } from '@/components/publisher/metadata';

export function generateMetadata(): Promise<Metadata> {
  return portalMetadata();
}

export default async function JournalsPage() {
  const publisher = await getPublisher();
  if (!publisher) throw new Error('The publisher portal could not be loaded');
  return <PublisherPortal publisher={publisher} />;
}
