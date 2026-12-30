import type { CSSProperties } from 'react';
import { useTranslations } from 'next-intl';
import { ArrowRightIcon } from '@heroicons/react/24/outline';
import type { PortalJournal, PublicPublisher } from '@/lib/api';
import { journalHref, otherWebsite } from '@/lib/publisher';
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

/** The WhatsApp mark from Simple Icons (CC0). */
function WhatsAppIcon() {
  return (
    <svg aria-hidden viewBox="0 0 24 24" fill="currentColor" className="h-4 w-4 text-success">
      <path d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0012.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 005.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 00-3.48-8.413Z" />
    </svg>
  );
}

/** The publisher's public page: who they are and every journal on this install. */
export default function PublisherPortal({ publisher }: { publisher: PublicPublisher }) {
  const t = useTranslations('publisher.portal');
  const tNav = useTranslations('nav');
  const name = publisher.name || t('defaultName');
  const accent = accentVars(publisher.accent);
  const { journals } = publisher;
  const website = otherWebsite(publisher.website_url, process.env.NEXT_PUBLIC_APP_URL);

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

      <footer className="@container mt-16 border-t border-border-subtle">
        <div className="mx-auto flex max-w-6xl flex-col gap-4 px-4 py-6 text-sm text-text-subtle sm:px-8 @4xl:grid @4xl:grid-cols-[1fr_auto_1fr] @4xl:items-center">
          <div className="space-y-1">
            <p>
              © {new Date().getFullYear()} {name}
            </p>
            {publisher.address && (
              <address className="max-w-80 whitespace-pre-line not-italic">{publisher.address}</address>
            )}
          </div>
          {(publisher.contact_email || website || publisher.whatsapp) && (
            <p className="flex flex-wrap items-center gap-x-4 gap-y-2 @4xl:max-w-96 @4xl:justify-center @4xl:text-center @6xl:max-w-2xl">
              {publisher.contact_email && (
                <span>
                  {t('contact')}:{' '}
                  <a href={`mailto:${publisher.contact_email}`} className="link inline-block py-0.5 underline">
                    {publisher.contact_email}
                  </a>
                </span>
              )}
              {website && (
                <span>
                  {t('website')}:{' '}
                  <a href={website} className="link inline-block break-all py-0.5 underline" rel="noopener">
                    {website.replace(/^https?:\/\//, '').replace(/\/$/, '')}
                  </a>
                </span>
              )}
              {publisher.whatsapp && (
                <a
                  href={`https://wa.me/${publisher.whatsapp}`}
                  target="_blank"
                  rel="noreferrer"
                  className="btn-secondary px-3 py-1.5"
                >
                  <WhatsAppIcon /> WhatsApp
                </a>
              )}
            </p>
          )}
          <div className="@4xl:col-start-3 @4xl:justify-self-end">
            <PoweredBy />
          </div>
        </div>
      </footer>
    </div>
  );
}
