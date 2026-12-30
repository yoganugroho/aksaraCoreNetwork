import Link from 'next/link';
import { useTranslations } from 'next-intl';
import type { PublicJournal } from '@/lib/api';
import { platformHref } from './links';
import { journalNav } from './nav';
import LetterMark from './LetterMark';
import SiteImage from './SiteImage';

export default function SiteHeader({
  journal,
  homeHref,
  nameInHero,
}: {
  journal: PublicJournal;
  homeHref: string;
  nameInHero: boolean;
}) {
  const t = useTranslations('site');
  const menu = journalNav(journal, homeHref);
  return (
    <header className="border-b border-border-subtle bg-bg">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3 sm:px-8">
        <Link
          href={homeHref}
          className="min-w-0 font-serif text-base font-semibold leading-tight text-text line-clamp-2 sm:text-lg"
        >
          {journal.site.logo ? (
            <SiteImage
              image={journal.site.logo}
              alt={t('logoAlt', { journal: journal.name })}
              eager
              className="logo-plate h-10 w-auto max-w-[min(100%,12rem)] object-contain object-left sm:h-20 sm:max-w-[min(100%,20rem)]"
            />
          ) : nameInHero ? (
            <>
              <LetterMark name={journal.name} />
              <span className="sr-only">{journal.name}</span>
            </>
          ) : (
            journal.name
          )}
        </Link>
        <nav aria-label={t('nav.account')} className="flex flex-shrink-0 items-center gap-2">
          <a href={platformHref('/login')} className="btn-ghost text-sm">
            {t('nav.signIn')}
          </a>
          {journal.open_for_submissions && (
            <a
              href={platformHref(`/dashboard/submit?journal=${encodeURIComponent(journal.short_name)}`)}
              className="btn-primary text-sm"
            >
              <span className="sm:hidden">{t('nav.submitShort')}</span>
              <span className="hidden sm:inline">{t('nav.submit')}</span>
            </a>
          )}
        </nav>
      </div>
      {menu.length > 0 && (
        <nav aria-label={t('nav.label')} className="mx-auto max-w-6xl overflow-x-auto px-4 sm:px-8">
          <ul className="flex gap-1 whitespace-nowrap pb-2 text-sm">
            {menu.map((item) => (
              <li key={item.label}>
                <Link href={item.href} className="inline-block rounded-md px-2 py-1.5 text-text-muted hover:bg-surface-sunken hover:text-text">
                  {t(`nav.${item.label}`)}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      )}
    </header>
  );
}
