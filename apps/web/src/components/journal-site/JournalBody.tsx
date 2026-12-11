import Link from 'next/link';
import { useTranslations } from 'next-intl';
import type { PublicJournal } from '@/lib/api';
import { guidelinesExcerpt, journalPath } from './nav';

function Prose({ id, title, body }: { id: string; title: string; body: string | null }) {
  if (!body) return null;
  return (
    <section aria-labelledby={id} className="py-8 first:pt-0">
      <h2 id={id} className="font-serif text-2xl font-semibold text-text">{title}</h2>
      <p className="mt-3 max-w-prose whitespace-pre-wrap text-base leading-relaxed text-text">{body}</p>
    </section>
  );
}

/** The opening of the guidelines, linking to their own page when there is more to read. */
function GuidelinesTeaser({ body, href }: { body: string | null; href: string }) {
  const t = useTranslations('site');
  if (!body) return null;
  const excerpt = guidelinesExcerpt(body);
  return (
    <section aria-labelledby="guidelines" className="py-8 first:pt-0">
      <h2 id="guidelines" className="font-serif text-2xl font-semibold text-text">{t('nav.guidelines')}</h2>
      <p className="mt-3 max-w-prose whitespace-pre-wrap text-base leading-relaxed text-text">{excerpt.text}</p>
      {excerpt.more && (
        <Link href={href} className="link mt-3 inline-block text-sm font-medium">
          {t('body.readGuidelines')}
        </Link>
      )}
    </section>
  );
}

/** About, scope and the start of the author guidelines: the journal's own words. */
export default function JournalBody({ journal, homeHref }: { journal: PublicJournal; homeHref: string }) {
  const t = useTranslations('site');
  const empty = !journal.description && !journal.scope && !journal.author_guidelines;
  return (
    <div className="divide-y divide-border-subtle">
      <Prose id="about" title={t('nav.about')} body={journal.description} />
      <Prose id="scope" title={t('nav.scope')} body={journal.scope} />
      <GuidelinesTeaser body={journal.author_guidelines} href={journalPath(homeHref, '/guidelines')} />
      {empty && <p className="text-sm text-text-muted">{t('body.empty')}</p>}
    </div>
  );
}
