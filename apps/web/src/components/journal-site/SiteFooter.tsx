import { useTranslations } from 'next-intl';
import type { PublicJournal } from '@/lib/api';
import PoweredBy from '@/components/PoweredBy';
import { platformHref } from './links';
import SiteImage from './SiteImage';

export default function SiteFooter({ journal }: { journal: PublicJournal }) {
  const t = useTranslations('site');
  const publisher = journal.published_by;
  return (
    <footer className="mt-16 border-t border-border-subtle">
      <div className="mx-auto flex max-w-6xl flex-col gap-4 px-4 py-6 text-xs text-text-subtle sm:flex-row sm:flex-wrap sm:items-end sm:justify-between sm:px-8">
        <div className="space-y-3">
          {publisher ? (
            <p className="flex items-center gap-2">
              <span>{t('publishedBy')}</span>
              <a
                href={platformHref(publisher.home_page === 'PORTAL' ? '/' : '/journals')}
                className="inline-flex rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                {publisher.logo ? (
                  <SiteImage
                    image={publisher.logo}
                    alt={publisher.name}
                    className="logo-plate h-10 w-auto max-w-[10rem] object-contain object-left"
                  />
                ) : (
                  <span className="link py-1">{publisher.name}</span>
                )}
              </a>
            </p>
          ) : (
            <p>
              © {new Date().getFullYear()} {journal.publisher || journal.name}
            </p>
          )}
          {journal.license && (
            <p>
              {t('facts.license')}:{' '}
              <a href={journal.license.url} target="_blank" rel="noreferrer" className="link inline-block py-1">
                {journal.license.name}
              </a>
            </p>
          )}
        </div>
        <PoweredBy />
      </div>
    </footer>
  );
}
