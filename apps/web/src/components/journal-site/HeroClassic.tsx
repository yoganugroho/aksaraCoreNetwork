import { useTranslations } from 'next-intl';
import type { PublicJournal } from '@/lib/api';
import StatusBadge from './StatusBadge';
import { issnLine } from './format';

export default function HeroClassic({ journal }: { journal: PublicJournal }) {
  const issn = issnLine(journal, useTranslations('site'));
  return (
    <section className="border-b border-border-subtle bg-surface">
      <div className="mx-auto max-w-6xl px-4 py-12 sm:px-8 sm:py-16">
        {journal.publisher && (
          <p className="text-xs font-semibold uppercase tracking-wide text-text-subtle">{journal.publisher}</p>
        )}
        <h1 className="mt-2 max-w-3xl font-serif text-3xl font-semibold text-text sm:text-5xl">{journal.name}</h1>
        <div className="mt-6 flex flex-wrap items-center gap-3 text-sm text-text-muted">
          <StatusBadge open={journal.open_for_submissions} />
          {issn && <span className="tabular-nums">{issn}</span>}
        </div>
      </div>
    </section>
  );
}
