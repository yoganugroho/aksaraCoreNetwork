/**
 * The root page of a public demo instance (docs/design/demo-mode.md §6.2),
 * in place of the landing page: pick a role and you're in. Server-rendered;
 * only the role buttons run in the browser.
 */
import Link from 'next/link';
import { getTranslations } from 'next-intl/server';
import Wordmark from '@/components/Wordmark';
import ThemeToggle from '@/components/ThemeToggle';
import type { DemoStatus } from '@/lib/demo';
import DemoRoles from './DemoRoles';

export default async function DemoLaunchpad({ demo }: { demo: DemoStatus }) {
  const t = await getTranslations('demo');
  return (
    <div className="min-h-dvh">
      <header className="border-b border-border bg-bg">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <Wordmark />
          <div className="flex items-center gap-2">
            <ThemeToggle />
            <Link href="/login" className="btn-ghost">{t('signIn')}</Link>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-12 sm:px-6 md:py-16">
        <span className="badge badge-info">{t('badge')}</span>
        <h1 className="mt-4 font-serif text-3xl font-semibold leading-tight text-text sm:text-4xl">{t('title')}</h1>
        <p className="mt-4 max-w-2xl text-lg leading-relaxed text-text-muted">{t('lede')}</p>
        <p className="mt-2 max-w-2xl text-sm text-text-muted">{demo.resets_daily ? t('resets') : t('shared')}</p>
        <div className="mt-10">
          <DemoRoles accounts={demo.accounts} variant="cards" />
        </div>
        <nav aria-label={t('more')} className="mt-10 flex flex-wrap gap-x-6 gap-y-2 text-sm">
          {demo.sample_journal_short_name && (
            <Link href={`/j/${demo.sample_journal_short_name}`} className="link">{t('sampleJournal')}</Link>
          )}
          <a href="https://aksara.science" className="link">{t('about')}</a>
        </nav>
      </main>
    </div>
  );
}
