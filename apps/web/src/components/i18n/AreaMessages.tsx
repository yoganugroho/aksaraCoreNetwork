import { NextIntlClientProvider } from 'next-intl';
import { getMessages } from 'next-intl/server';
import { AREAS, SHARED, pick } from '@/i18n/areas';

/**
 * Sends client components the shared messages plus one area's (src/i18n/areas.ts).
 * A server component, used by the area's layout. next-intl doesn't merge a
 * nested provider's messages with the outer one's, so the shared ones come
 * again here.
 */
export default async function AreaMessages({ area, children }: { area: keyof typeof AREAS; children: React.ReactNode }) {
  const messages = await getMessages();
  return (
    <NextIntlClientProvider messages={pick(messages, [...SHARED, ...AREAS[area]])}>{children}</NextIntlClientProvider>
  );
}
