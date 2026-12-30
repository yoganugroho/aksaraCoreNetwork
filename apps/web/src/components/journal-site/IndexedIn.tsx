/* eslint-disable @next/next/no-img-element -- live badges are hotlinked from
   their provider (see lib/badge-embed), not served by the API. */
import { useTranslations } from 'next-intl';
import type { PublicIndexer } from '@/lib/api';
import SiteImage from './SiteImage';

const FOCUS = 'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2';

/**
 * "Indexed in" entries, in the manager's order; each opens the service in a new tab.
 * Live badges (SCImago, openJR) get their own row above the logo tiles. Nothing when empty.
 */
export default function IndexedIn({ indexers }: { indexers: PublicIndexer[] }) {
  const t = useTranslations();
  if (indexers.length === 0) return null;
  const badges = indexers.filter((x) => x.badge_url);
  const tiles = indexers.filter((x) => !x.badge_url);
  return (
    <section aria-labelledby="indexing" className="py-8">
      <h2 id="indexing" className="font-serif text-2xl font-semibold text-text">{t('site.indexedIn')}</h2>
      {badges.length > 0 && (
        <ul className="mt-5 flex flex-wrap items-start gap-4">
          {badges.map((x, i) => (
            <li key={`${x.name}-${i}`} className="max-w-full">
              <a href={x.url} target="_blank" rel="noopener noreferrer" className={`block rounded-sm ${FOCUS}`}>
                <img
                  src={x.badge_url!}
                  alt={t('site.badgeAlt', { name: x.name })}
                  loading="lazy"
                  referrerPolicy="no-referrer"
                  className="h-auto max-w-full"
                />
                <span className="sr-only"> {t('common.opensInNewTab')}</span>
              </a>
            </li>
          ))}
        </ul>
      )}
      {tiles.length > 0 && (
        <ul className="mt-5 flex flex-wrap items-center gap-3">
          {tiles.map((x, i) => (
            <li key={`${x.name}-${i}`}>
              <a
                href={x.url}
                target="_blank"
                rel="noopener noreferrer"
                className={`flex h-16 min-w-[7rem] items-center justify-center rounded-md border border-border-subtle bg-surface px-4 transition-colors hover:border-border ${FOCUS}`}
              >
                {x.logo ? (
                  <SiteImage image={x.logo} alt={x.name} className="logo-plate h-10 w-auto max-w-[9rem] object-contain" />
                ) : (
                  <span className="text-sm font-semibold text-text">{x.name}</span>
                )}
                <span className="sr-only"> {t('common.opensInNewTab')}</span>
              </a>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
