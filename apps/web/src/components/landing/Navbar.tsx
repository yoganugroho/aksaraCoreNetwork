import { useTranslations } from 'next-intl';
import Wordmark from '@/components/Wordmark';
import ThemeToggle from '@/components/ThemeToggle';
import { NavActions } from './AuthLinks';

// Each link's name is landing.nav.<id>
const links = [
  { href: '#features', id: 'features' },
  { href: '#how-it-works', id: 'howItWorks' },
  { href: '#for-reviewers', id: 'forReviewers' },
  { href: '#roadmap', id: 'roadmap' },
] as const;

export default function Navbar() {
  const t = useTranslations('landing.nav');

  return (
    <header className="sticky top-0 z-40 border-b border-border bg-bg">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
        <Wordmark />
        <nav aria-label={t('sections')} className="hidden items-center gap-6 md:flex">
          {links.map((l) => (
            <a key={l.href} href={l.href} className="text-sm text-text-muted transition-colors hover:text-text">
              {t(l.id)}
            </a>
          ))}
        </nav>
        <div className="flex items-center gap-2">
          <ThemeToggle />
          <NavActions dashboard={t('dashboard')} signIn={t('signIn')} getStarted={t('getStarted')} />
        </div>
      </div>
    </header>
  );
}
