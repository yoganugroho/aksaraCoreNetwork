import type { CSSProperties } from 'react';
import { useTranslations } from 'next-intl';
import { ArrowRightIcon } from '@heroicons/react/24/outline';
import type { PortalJournal, PublicPublisher } from '@/lib/api';
import { journalHref } from '@/lib/publisher';
import LetterMark from '@/components/journal-site/LetterMark';
import SiteImage from '@/components/journal-site/SiteImage';
import StatusBadge from '@/components/journal-site/StatusBadge';
import { FONT_PAIRS } from '@/components/journal-site/fonts';
import { accentVars } from '@/components/journal-site/accent';
import { platformHref } from '@/components/journal-site/links';
import PoweredBy from '@/components/PoweredBy';

function JournalRow({ journal }: { journal: PortalJournal }) {
  const t = useTranslations('publisher.portal');
  return (
    <li className="group relative grid grid-cols-[minmax(0,1fr)_auto] gap-4 py-6 sm:grid-cols-[12rem_minmax(0,1fr)_auto] sm:gap-6">
      {/* Wide, for the 4:1 logos the settings ask for; above the name on phones */}
      <div
        className={`col-span-full flex h-14 items-center justify-center overflow-hidden rounded-md border border-border-subtle bg-surface sm:col-span-1 sm:h-[4.5rem] sm:w-full ${journal.logo ? 'w-48' : 'w-14'}`}
      >
        {journal.logo ? (
          <SiteImage image={journal.logo} alt="" className="logo-plate h-full w-full object-contain p-1" />
        ) : (
          <span aria-hidden className="font-serif text-xl font-semibold text-text-subtle">
            {journal.name.charAt(0).toUpperCase()}
          </span>
        )}
      </div>
      <div className="min-w-0">
        <h3 className="font-serif text-lg font-semibold leading-snug text-text sm:text-xl">
          <a
            href={journalHref(journal)}
            className="rounded-sm transition-colors group-hover:text-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring after:absolute after:inset-0"
          >
            {journal.name}
            {journal.custom_domain && <span className="sr-only"> {t('ownSite')}</span>}
          </a>
        </h3>
        {journal.description && (
          <p className="mt-1 line-clamp-3 max-w-3xl text-sm text-text-muted">{journal.description}</p>
        )}
        <div className="mt-3">
          <StatusBadge open={journal.open_for_submissions} />
        </div>
      </div>
      <ArrowRightIcon
        aria-hidden
        className="h-5 w-5 self-center text-text-subtle transition group-hover:translate-x-1 group-hover:text-brand"
      />
    </li>
  );
}

/** The publisher's public page: who they are and every journal on this install. */
export default function PublisherPortal({ publisher }: { publisher: PublicPublisher }) {
  const t = useTranslations('publisher.portal');
  const tNav = useTranslations('nav');
  const name = publisher.name || t('defaultName');
  const accent = accentVars(publisher.accent);
  const { journals } = publisher;

  return (
    <div
      className={`journal-site flex min-h-dvh flex-col bg-bg ${FONT_PAIRS.NEWSREADER_INTER.className}`}
      data-accent={Object.keys(accent).length > 0 ? '' : undefined}
      style={accent as CSSProperties}
    >
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-sm"
      >
        {tNav('skip')}
      </a>

      <header className="border-b border-border-subtle bg-bg">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-2 sm:px-8">
          {publisher.logo ? (
            <SiteImage
              image={publisher.logo}
              alt={t('logoAlt', { name })}
              eager
              className="logo-plate h-14 w-auto min-w-0 max-w-[14rem] object-contain object-left sm:h-20 sm:max-w-[20rem]"
            />
          ) : (
            <LetterMark name={name} />
          )}
          <a href={platformHref('/login')} className="btn-ghost -mr-4 flex-shrink-0 text-sm">
            {t('signIn')}
          </a>
        </div>
      </header>

      <main id="main" tabIndex={-1} className="flex-1 focus:outline-none">
        {publisher.cover ? (
          <>
            {/* The scrim keeps the name readable on any photo (see HeroCover); longer text goes below it */}
            <section className="relative isolate overflow-hidden bg-text">
              <SiteImage
                image={publisher.cover}
                alt=""
                eager
                className="absolute inset-0 -z-10 h-full w-full object-cover"
              />
              <div aria-hidden className="absolute inset-0 -z-10 bg-black/60" />
              <div className="mx-auto flex min-h-[14rem] max-w-6xl flex-col justify-end px-4 py-10 sm:min-h-[20rem] sm:px-8 sm:py-12">
                <h1 className="max-w-3xl font-serif text-3xl font-semibold text-white sm:text-5xl">{name}</h1>
              </div>
            </section>
            {publisher.about && (
              <div className="mx-auto max-w-6xl px-4 pt-10 sm:px-8">
                <p className="max-w-2xl whitespace-pre-line text-base leading-relaxed text-text sm:text-lg sm:leading-relaxed">
                  {publisher.about}
                </p>
              </div>
            )}
          </>
        ) : (
          <section className="border-b border-border-subtle bg-surface">
            <div className="mx-auto max-w-6xl px-4 py-12 sm:px-8 sm:py-16">
              <h1 className="max-w-3xl font-serif text-3xl font-semibold text-text sm:text-5xl">{name}</h1>
              {publisher.about && (
                <p className="mt-4 max-w-2xl whitespace-pre-line text-base text-text-muted sm:text-lg">{publisher.about}</p>
              )}
            </div>
          </section>
        )}

        <section aria-labelledby="journals-title" className="mx-auto max-w-6xl px-4 py-10 sm:px-8">
          <div className="flex items-baseline justify-between gap-4 border-b border-border-subtle pb-3">
            <h2 id="journals-title" className="font-serif text-2xl font-semibold text-text">
              {t('journals')}
            </h2>
            {journals.length > 0 && (
              <p className="text-sm tabular-nums text-text-subtle">{t('count', { count: journals.length })}</p>
            )}
          </div>
          {journals.length === 0 ? (
            <div role="status" className="py-12">
              <p className="font-medium text-text">{t('empty')}</p>
              <p className="mt-1 text-sm text-text-muted">{t('emptyHint')}</p>
            </div>
          ) : (
            <ul role="list" className="divide-y divide-border-subtle">
              {journals.map((j) => (
                <JournalRow key={j.short_name} journal={j} />
              ))}
            </ul>
          )}
        </section>
      </main>

      <footer className="mt-16 border-t border-border-subtle">
        <div className="mx-auto flex max-w-6xl flex-col gap-4 px-4 py-6 text-sm text-text-subtle sm:flex-row sm:items-start sm:justify-between sm:px-8">
          <div className="space-y-1">
            <p>
              © {new Date().getFullYear()} {name}
            </p>
            {(publisher.contact_email || publisher.website_url) && (
              <p className="flex flex-wrap gap-x-4 gap-y-1">
                {publisher.contact_email && (
                  <span>
                    {t('contact')}:{' '}
                    <a href={`mailto:${publisher.contact_email}`} className="link inline-block py-0.5">
                      {publisher.contact_email}
                    </a>
                  </span>
                )}
                {publisher.website_url && (
                  <span>
                    {t('website')}:{' '}
                    <a href={publisher.website_url} className="link inline-block break-all py-0.5" rel="noopener">
                      {publisher.website_url.replace(/^https?:\/\//, '').replace(/\/$/, '')}
                    </a>
                  </span>
                )}
              </p>
            )}
          </div>
          <PoweredBy />
        </div>
      </footer>
    </div>
  );
}
