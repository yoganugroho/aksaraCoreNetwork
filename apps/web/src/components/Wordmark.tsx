import Link from 'next/link';
import { useTranslations } from 'next-intl';

// Two versions of the logo; globals.css shows the one that fits the theme.
// Source files: LogoAksara / aksara.science-LP. 256×72 px, shown at 36 px high.
export default function Wordmark({ href = '/', className = '' }: { href?: string; className?: string }) {
  const t = useTranslations('common');
  return (
    <Link href={href} className={`inline-flex items-center ${className}`} aria-label={t('home')}>
      {/* eslint-disable-next-line @next/next/no-img-element -- small static files; next/image adds nothing here */}
      <img src="/brand/logo.webp" alt="" width={128} height={36} className="logo-light h-9 w-auto" />
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/brand/logo-dark.webp" alt="" width={128} height={36} className="logo-dark h-9 w-auto" />
    </Link>
  );
}
