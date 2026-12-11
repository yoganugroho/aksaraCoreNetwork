import { useTranslations } from 'next-intl';
import type { PublicBoardMember } from '@/lib/api';
import SiteImage from './SiteImage';

function initials(name: string) {
  return name
    .split(/\s+/)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join('');
}

/** The editorial board, in the order the manager set. Nothing when empty. */
export default function BoardGrid({ board }: { board: PublicBoardMember[] }) {
  const t = useTranslations();
  if (board.length === 0) return null;
  return (
    <section aria-labelledby="board" className="@container py-8">
      <h2 id="board" className="font-serif text-2xl font-semibold text-text">{t('site.nav.board')}</h2>
      <ul className="mt-5 grid gap-4 @lg:grid-cols-2">
        {board.map((m, i) => (
          <li key={`${m.name}-${i}`} className="flex items-start gap-4">
            {m.photo ? (
              <SiteImage image={m.photo} alt={m.name} className="h-16 w-16 flex-shrink-0 rounded-full object-cover" />
            ) : (
              <span
                aria-hidden
                className="flex h-16 w-16 flex-shrink-0 items-center justify-center rounded-full bg-surface-sunken text-sm font-semibold text-text-muted"
              >
                {initials(m.name)}
              </span>
            )}
            <div className="min-w-0">
              <h3 className="font-sans text-base font-semibold text-text">{m.name}</h3>
              {m.title && <p className="text-sm text-text-muted">{m.title}</p>}
              {m.affiliation && <p className="text-sm text-text-subtle">{m.affiliation}</p>}
              {m.orcid_ref && (
                <a
                  href={`https://orcid.org/${m.orcid_ref}`}
                  target="_blank"
                  rel="noreferrer"
                  className="link mt-1 inline-block text-xs tabular-nums"
                >
                  {t('site.orcid', { id: m.orcid_ref })}
                  <span className="sr-only"> {t('common.opensInNewTab')}</span>
                </a>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
