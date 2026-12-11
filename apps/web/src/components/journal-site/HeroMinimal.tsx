import { useTranslations } from 'next-intl';
import type { PublicJournal } from '@/lib/api';
import StatusBadge from './StatusBadge';
import { issnLine } from './format';

/** Text-only hero: name, publisher and status on one quiet band. */
export default function HeroMinimal({ journal }: { journal: PublicJournal }) {
  const issn = issnLine(journal, useTranslations('site'));
  return (
    <section className="mx-auto max-w-3xl px-4 pt-12 sm:px-8 sm:pt-16">
      <h1 className="font-serif text-3xl font-semibold text-text sm:text-4xl">{journal.name}</h1>
      <p className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2 text-sm text-text-muted">
        {journal.publisher && <span>{journal.publisher}</span>}
        {issn && <span className="tabular-nums">{issn}</span>}
        <StatusBadge open={journal.open_for_submissions} />
      </p>
      <hr className="mt-8 border-border-subtle" />
    </section>
  );
}
