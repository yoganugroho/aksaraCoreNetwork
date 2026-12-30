import { useTranslations } from 'next-intl';
import type { PublicJournal } from '@/lib/api';
import PoweredBy from '@/components/PoweredBy';
import { platformHref } from './links';
import SiteImage from './SiteImage';

export default function SiteFooter({ journal }: { journal: PublicJournal }) {
  const t = useTranslations('site');
  const publisher = journal.published_by;
  return (
    <footer className="@container mt-16 border-t border-border-subtle">
      {/* One line where the footer itself is wide enough: the dashboard preview is narrow on a wide screen */}
      <div className="mx-auto flex max-w-6xl flex-col gap-4 px-4 py-6 text-xs text-text-subtle sm:px-8 @2xl:grid @2xl:grid-cols-[1fr_auto_1fr] @2xl:items-center">
        {publisher ? (
          <p className="flex items-center gap-2">
            <span className="whitespace-nowrap">{t('publishedBy')}</span>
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
        <div className="@2xl:col-start-3 @2xl:justify-self-end">
          <PoweredBy />
        </div>
      </div>
    </footer>
  );
}
