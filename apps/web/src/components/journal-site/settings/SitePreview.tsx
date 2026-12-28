'use client';

import { useTranslations } from 'next-intl';
import type { PublicJournal } from '@/lib/api';
import SiteShell from '../SiteShell';
import { Hero } from '../PublicJournalPage';
import BoardGrid from '../BoardGrid';
import IndexedIn from '../IndexedIn';

/**
 * The real public components with unsaved choices: one collapsible panel,
 * sticky beside the form on wide screens and below it on narrow ones.
 * `inert` keeps the preview's links and headings out of keyboard and
 * screen-reader navigation.
 */
export default function SitePreview({ journal, homeHref }: { journal: PublicJournal; homeHref: string }) {
  const t = useTranslations('siteSettings.page');
  return (
    <div className="xl:sticky xl:top-20 xl:self-start">
      <details open className="card p-4">
        <summary className="cursor-pointer text-sm font-medium text-text">{t('preview')}</summary>
        <div inert className="mt-3 overflow-hidden rounded-md border border-border">
          <SiteShell journal={journal} homeHref={homeHref} nameInHero preview>
            <Hero journal={journal} />
            {(journal.board.length > 0 || journal.indexers.length > 0) && (
              <div className="px-4 sm:px-8">
                <IndexedIn indexers={journal.indexers} />
                <BoardGrid board={journal.board.slice(0, 4)} />
              </div>
            )}
          </SiteShell>
        </div>
      </details>
    </div>
  );
}
