import { useTranslations } from 'next-intl';
import type { PublicJournal } from '@/lib/api';
import StatusBadge from './StatusBadge';
import SiteImage from './SiteImage';
import { issnLine } from './format';

/**
 * Full-width cover photo with the name over it. The scrim keeps white text
 * at 4.5:1 or better whatever the photo: at 60% black the lightest possible
 * pixel (white) composites to rgb(102,102,102), 5.7:1 against white text.
 */
export default function HeroCover({ journal }: { journal: PublicJournal }) {
  const cover = journal.site.cover!;
  const issn = issnLine(journal, useTranslations('site'));
  return (
    <section className="relative isolate overflow-hidden bg-text">
      <SiteImage
        image={cover}
        alt=""
        eager
        className="absolute inset-0 -z-10 h-full w-full object-cover"
      />
      <div aria-hidden className="absolute inset-0 -z-10 bg-black/60" />
      <div className="mx-auto flex min-h-[18rem] max-w-6xl flex-col justify-end px-4 py-12 sm:min-h-[24rem] sm:px-8 sm:py-16">
        {journal.publisher && (
          <p className="text-xs font-semibold uppercase tracking-wide text-white/85">{journal.publisher}</p>
        )}
        <h1 className="mt-2 max-w-3xl font-serif text-3xl font-semibold text-white sm:text-5xl">{journal.name}</h1>
        <div className="mt-6 flex flex-wrap items-center gap-3 text-sm text-white/85">
          <span className="rounded-full bg-surface">
            <StatusBadge open={journal.open_for_submissions} />
          </span>
          {issn && <span className="tabular-nums">{issn}</span>}
        </div>
      </div>
    </section>
  );
}
