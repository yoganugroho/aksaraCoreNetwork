import { useTranslations } from 'next-intl';
import type { PublicJournal } from '@/lib/api';
import SiteShell from './SiteShell';
import HeroClassic from './HeroClassic';
import HeroCover from './HeroCover';
import HeroMinimal from './HeroMinimal';
import JournalBody from './JournalBody';
import ApcSection from './ApcSection';
import JournalFacts from './JournalFacts';
import BoardGrid from './BoardGrid';
import IndexedIn from './IndexedIn';
import CurrentIssue from './CurrentIssue';
import type { PublicIssueRow } from '@/lib/server-api';

export function Hero({ journal }: { journal: PublicJournal }) {
  const { template, cover } = journal.site;
  if (template === 'COVER' && cover) return <HeroCover journal={journal} />;
  if (template === 'MINIMAL') return <HeroMinimal journal={journal} />;
  return <HeroClassic journal={journal} />; // also COVER without a photo
}

/** A journal's public homepage, composed from the site sections. */
export default function PublicJournalPage({
  journal,
  homeHref,
  issues = [],
}: {
  journal: PublicJournal;
  homeHref: string;
  /** Published issues, newest first (SPEC-publishing R7). */
  issues?: PublicIssueRow[];
}) {
  const t = useTranslations('site');
  const minimal = journal.site.template === 'MINIMAL';
  return (
    <SiteShell journal={journal} homeHref={homeHref} nameInHero>
      <Hero journal={journal} />
      {minimal ? (
        <div className="mx-auto max-w-3xl space-y-10 px-4 py-10 sm:px-8">
          <JournalBody journal={journal} homeHref={homeHref} />
          <ApcSection apc={journal.apc} />
          <CurrentIssue shortName={journal.short_name} issues={issues} />
          <IndexedIn indexers={journal.indexers} />
          <BoardGrid board={journal.board} />
          <JournalFacts journal={journal} />
        </div>
      ) : (
        <div className="mx-auto grid max-w-6xl gap-10 px-4 py-10 sm:px-8 lg:grid-cols-[minmax(0,1fr)_20rem] lg:gap-16">
          <div>
            <JournalBody journal={journal} homeHref={homeHref} />
            <ApcSection apc={journal.apc} />
          <CurrentIssue shortName={journal.short_name} issues={issues} />
            <IndexedIn indexers={journal.indexers} />
            <BoardGrid board={journal.board} />
          </div>
          <aside aria-label={t('facts.title')}>
            <JournalFacts journal={journal} />
          </aside>
        </div>
      )}
    </SiteShell>
  );
}
