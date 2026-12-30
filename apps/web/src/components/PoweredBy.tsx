import { useTranslations } from 'next-intl';

/**
 * "Powered by" and the Aksara Core Network logo, for public footers. Both
 * versions of the logo, like Wordmark: globals.css shows the one for the theme.
 */
export default function PoweredBy() {
  const t = useTranslations('site');
  return (
    <p className="flex items-center gap-2 whitespace-nowrap">
      <span>{t('poweredBy')}</span>
      <a href="https://aksara.science" className="inline-flex rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
        {/* eslint-disable-next-line @next/next/no-img-element -- small static files; next/image adds nothing here */}
        <img src="/brand/logo.webp" alt="Aksara Core Network" width={85} height={24} className="logo-light h-6 w-auto" />
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/brand/logo-dark.webp" alt="Aksara Core Network" width={85} height={24} className="logo-dark h-6 w-auto" />
      </a>
    </p>
  );
}
