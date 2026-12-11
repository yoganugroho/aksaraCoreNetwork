import { useTranslations } from 'next-intl';
import type { PublicJournal } from '@/lib/api';
import SiteShell from './SiteShell';

/** The journal's author guidelines on a page of their own. */
export default function GuidelinesPage({ journal, homeHref }: { journal: PublicJournal; homeHref: string }) {
  const t = useTranslations('site');
  return (
    <SiteShell journal={journal} homeHref={homeHref}>
      <article className="mx-auto max-w-3xl px-4 py-10 sm:px-8">
        <p className="text-sm text-text-muted">{journal.name}</p>
        <h1 className="mt-1 font-serif text-3xl font-semibold text-text sm:text-4xl">{t('nav.guidelines')}</h1>
        <p className="mt-6 max-w-prose whitespace-pre-wrap text-base leading-relaxed text-text">{journal.author_guidelines}</p>
      </article>
    </SiteShell>
  );
}
