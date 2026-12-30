import type { CSSProperties, ReactNode } from 'react';
import { useTranslations } from 'next-intl';
import type { PublicJournal } from '@/lib/api';
import SiteHeader from './SiteHeader';
import SiteFooter from './SiteFooter';
import { FONT_PAIRS } from './fonts';
import { accentVars } from './accent';

/** Page frame for a journal's public site: theme, skip link, header, main, footer. */
export default function SiteShell({
  journal,
  homeHref,
  children,
  nameInHero = false,
  preview = false,
}: {
  journal: PublicJournal;
  homeHref: string;
  children: ReactNode;
  /** The page opens with the journal's name: the header doesn't write it again. */
  nameInHero?: boolean;
  /** Inside the dashboard: no skip link or <main>, and nothing focusable. */
  preview?: boolean;
}) {
  const t = useTranslations('nav');
  const accent = accentVars(journal.site.accent);
  const hasAccent = Object.keys(accent).length > 0;
  return (
    <div
      className={`journal-site ${preview ? '' : 'flex min-h-dvh flex-col'} bg-bg ${FONT_PAIRS[journal.site.font].className}`}
      data-accent={hasAccent ? '' : undefined}
      style={accent as CSSProperties}
    >
      {!preview && (
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-sm"
        >
          {t('skip')}
        </a>
      )}
      <SiteHeader journal={journal} homeHref={homeHref} nameInHero={nameInHero} />
      {preview ? (
        <div>{children}</div>
      ) : (
        <main id="main" tabIndex={-1} className="flex-1 focus:outline-none">
          {children}
        </main>
      )}
      <SiteFooter journal={journal} />
    </div>
  );
}
