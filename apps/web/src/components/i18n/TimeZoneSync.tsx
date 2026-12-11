'use client';

/**
 * Keeps the time-zone cookie at the browser's own zone (tasks/web-i18n L9).
 * The server formats dates in the cookie's zone (UTC without one), and the
 * browser in the same one, so pages hydrate alike; when the cookie was
 * missing or out of date, the page is fetched again once in the right zone.
 */
import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { cookieTimeZone, timeZoneCookie } from '@/i18n/locale';

export default function TimeZoneSync() {
  const router = useRouter();
  useEffect(() => {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (!zone || cookieTimeZone(document.cookie) === zone) return;
    document.cookie = timeZoneCookie(zone);
    router.refresh();
  }, [router]);
  return null;
}
