'use client';

import { useEffect, useState } from 'react';
import { useRouter, usePathname } from 'next/navigation';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useAuth } from '@/contexts/AuthContext';
import { ConfirmProvider } from '@/components/ConfirmDialog';
import DemoBanner from '@/components/demo/DemoBanner';
import NotificationBell from '@/components/NotificationBell';
import ResendVerificationButton from '@/components/ResendVerificationButton';
import ThemeToggle from '@/components/ThemeToggle';
import Wordmark from '@/components/Wordmark';
import { journalsApi, type JournalRole, type UserMe } from '@/lib/api';
import {
  ROLE_ORDER,
  STAFF_ROLES,
  canConfigureJournals,
  journalSections,
} from '@/lib/journalAccess';
import {
  DocumentTextIcon,
  CpuChipIcon,
  Cog6ToothIcon,
  ArrowRightStartOnRectangleIcon,
  BookOpenIcon,
  BeakerIcon,
  CircleStackIcon,
  BuildingLibraryIcon,
  PaperAirplaneIcon,
  InboxStackIcon,
  ClipboardDocumentCheckIcon,
  Bars3Icon,
  ArrowTopRightOnSquareIcon,
  XMarkIcon,
} from '@heroicons/react/24/outline';

// `label` is a key under nav.items in messages/en.json
type NavItem = { href: string; label: string; icon: typeof DocumentTextIcon };

const workspaceItems: NavItem[] = [
  { href: '/dashboard', label: 'manuscripts', icon: DocumentTextIcon },
  { href: '/dashboard/submit', label: 'submit', icon: PaperAirplaneIcon },
  { href: '/dashboard/submissions', label: 'submissions', icon: InboxStackIcon },
  { href: '/dashboard/reviews', label: 'reviews', icon: ClipboardDocumentCheckIcon },
];

// Platform admins and journal staff only (canConfigureJournals)
const configureItems: NavItem[] = [
  { href: '/dashboard/journal-specs', label: 'journalSpecs', icon: BookOpenIcon },
];

// Everyone: each user's own keys, documents and review criteria
const aiToolItems: NavItem[] = [
  { href: '/dashboard/knowledge-base', label: 'knowledgeBase', icon: CircleStackIcon },
  { href: '/dashboard/domain-frameworks', label: 'domainFrameworks', icon: BeakerIcon },
  { href: '/dashboard/providers', label: 'providers', icon: CpuChipIcon },
];

const settingsItem: NavItem = { href: '/dashboard/settings', label: 'settings', icon: Cog6ToothIcon };

function isItemActive(href: string, pathname: string) {
  if (href === '/dashboard') return pathname === '/dashboard' || pathname.startsWith('/dashboard/manuscripts');
  if (href === '/dashboard/providers') return pathname.startsWith(href) || pathname.startsWith('/dashboard/ai-runs');
  return pathname.startsWith(href);
}

/** Journals where the user holds a staff role, with the sub-pages they may open
 * (`label`: a key under journal.sections). A platform admin can open any journal;
 * the open one (`openJournalId`), if they are not staff of it, is added with `mine: false`. */
function staffJournals(user: UserMe | null, openJournalId: string | undefined, openJournalName: string) {
  const seen = new Map<string, { name: string; shortName: string }>();
  for (const m of user?.memberships ?? []) {
    if (STAFF_ROLES.includes(m.role)) {
      seen.set(m.journal_id, { name: m.journal_name, shortName: m.journal_short_name });
    }
  }
  const staff = [...seen].map(([id, { name, shortName }]) => ({
    id,
    name,
    publicHref: `/j/${shortName}` as string | null,
    links: journalSections(user, id),
    mine: true,
  }));
  if (!openJournalId || seen.has(openJournalId)) return staff;
  const links = journalSections(user, openJournalId);
  return links.length > 0
    ? [...staff, { id: openJournalId, name: openJournalName, publicHref: null, links, mine: false }]
    : staff;
}

/** The id of the journal the URL is in, when the user is not staff of it (so its name isn't in their memberships). */
function otherJournalId(user: UserMe | null, pathname: string) {
  const id = pathname.match(/^\/dashboard\/journals\/([^/]+)/)?.[1];
  const isStaff = user?.memberships?.some((m) => m.journal_id === id && STAFF_ROLES.includes(m.role));
  return id && !isStaff && journalSections(user, id).length > 0 ? id : undefined;
}

/** One chip per role, highest first (the role is a key under `roles`); journal names ride along for the tooltip and screen readers. */
function roleChips(user: UserMe | null) {
  const journalsByRole = new Map<string, string[]>();
  for (const r of user?.roles ?? []) journalsByRole.set(r, []);
  for (const m of user?.memberships ?? []) {
    journalsByRole.set(m.role, [...(journalsByRole.get(m.role) ?? []), m.journal_name]);
  }
  if (journalsByRole.size === 0) journalsByRole.set('AUTHOR', []);
  const rank = (r: string) => {
    // ROLE_ORDER is highest role first, so its order is the rank.
    const i = ROLE_ORDER.indexOf(r as JournalRole);
    return i === -1 ? ROLE_ORDER.length : i;
  };
  return [...journalsByRole]
    .sort(([a], [b]) => rank(a) - rank(b))
    .map(([role, journals]) => ({
      role,
      journals: journals.join(', '),
    }));
}

const VISIBLE_CHIPS = 2;

function NavLink({ item, pathname, onNavigate }: { item: NavItem; pathname: string; onNavigate: () => void }) {
  const t = useTranslations('nav.items');
  const active = isItemActive(item.href, pathname);
  return (
    <Link
      href={item.href}
      onClick={onNavigate}
      aria-current={active ? 'page' : undefined}
      className={`sidebar-link ${active ? 'active' : ''}`}
    >
      <item.icon className="h-4 w-4 flex-shrink-0" aria-hidden />
      {t(item.label)}
    </Link>
  );
}

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const { user, isLoading, isAuthenticated, logout } = useAuth();
  const t = useTranslations();
  const router = useRouter();
  const pathname = usePathname();
  const [queryClient] = useState(() => new QueryClient());
  const [navOpen, setNavOpen] = useState(false);
  const [showAllRoles, setShowAllRoles] = useState(false);
  const [otherJournal, setOtherJournal] = useState<{ id: string; name: string } | null>(null);
  const otherId = otherJournalId(user, pathname);

  // A journal the admin opened without being staff: load its name for the sidebar and top bar.
  useEffect(() => {
    if (!otherId || otherJournal?.id === otherId) return;
    journalsApi.get(otherId).then((res) => setOtherJournal({ id: otherId, name: res.data.name })).catch(() => {});
  }, [otherId, otherJournal?.id]);

  useEffect(() => {
    if (!isLoading && !isAuthenticated) {
      router.push('/login');
    }
  }, [isLoading, isAuthenticated, router]);

  // Escape closes the mobile drawer.
  useEffect(() => {
    if (!navOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setNavOpen(false);
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [navOpen]);

  if (isLoading) {
    return (
      <div className="min-h-dvh flex items-center justify-center">
        <p role="status" className="text-sm text-text-muted">{t('common.loading')}</p>
      </div>
    );
  }

  if (!isAuthenticated) return null;

  const handleLogout = async () => {
    await logout();
    router.push('/');
  };

  const closeNav = () => setNavOpen(false);

  const initials = (user?.full_name || user?.email || '?')
    .split(/\s+/)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join('');

  const otherName = otherJournal && otherJournal.id === otherId ? otherJournal.name : t('journal.sections.label');
  const journals = staffJournals(user, otherId, otherName);
  const journalGroups = [
    { heading: t('nav.myJournals'), items: journals.filter((j) => j.mine) },
    { heading: t('nav.otherJournal'), items: journals.filter((j) => !j.mine) },
  ].filter((g) => g.items.length > 0);
  const chips = roleChips(user);
  const shownChips = showAllRoles ? chips : chips.slice(0, VISIBLE_CHIPS);
  const hiddenCount = chips.length - VISIBLE_CHIPS;

  // Section label for the top bar, so deep pages keep their bearings.
  const currentJournal = journals.find((j) => pathname.startsWith(`/dashboard/journals/${j.id}`));
  const currentItem = [...workspaceItems, ...configureItems, ...aiToolItems, settingsItem].find((i) =>
    isItemActive(i.href, pathname),
  );
  const currentSection = currentJournal?.links.find((l) => pathname.startsWith(l.href));
  const journalCrumb = currentJournal
    ? currentJournal.mine
      ? t('nav.journalCrumb', { journal: currentJournal.name })
      : currentJournal.name
    : '';
  const crumb = currentJournal
    ? currentSection
      ? t('nav.sectionCrumb', { crumb: journalCrumb, section: t(`journal.sections.${currentSection.label}`) })
      : journalCrumb
    : currentItem
      ? t(`nav.items.${currentItem.label}`)
      : '';

  return (
    <QueryClientProvider client={queryClient}>
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[60] focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-sm focus:shadow-[var(--shadow-overlay)]"
      >
        {t('nav.skip')}
      </a>
      <div className="min-h-dvh lg:flex">
        {navOpen && (
          <div
            aria-hidden
            className="fixed inset-0 z-40 bg-text/30 animate-fade-in lg:hidden"
            onClick={closeNav}
          />
        )}

        <aside
          id="app-sidebar"
          className={`fixed inset-y-0 left-0 z-50 flex w-64 flex-col border-r border-border bg-surface transition-transform duration-[250ms] ease-(--motion-ease-out) motion-reduce:transition-none lg:sticky lg:top-0 lg:h-dvh lg:translate-x-0 ${
            navOpen ? 'translate-x-0' : '-translate-x-full'
          }`}
        >
          <div className="flex h-14 items-center justify-between border-b border-border px-4">
            <Wordmark href="/dashboard" />
            <button
              type="button"
              onClick={closeNav}
              aria-label={t('nav.closeMenu')}
              className="btn-ghost p-2 lg:hidden"
            >
              <XMarkIcon className="h-5 w-5" aria-hidden />
            </button>
          </div>

          <nav aria-label={t('nav.main')} className="flex-1 space-y-6 overflow-y-auto px-3 py-5">
            <div className="space-y-1">
              <p className="sidebar-section">{t('nav.workspace')}</p>
              {workspaceItems.map((item) => (
                <NavLink key={item.href} item={item} pathname={pathname} onNavigate={closeNav} />
              ))}
            </div>

            {journalGroups.map((g) => (
              <div key={g.heading} className="space-y-1">
                <p className="sidebar-section">{g.heading}</p>
                {g.items.map((j) => {
                  const inJournal = j.id === currentJournal?.id;
                  return (
                    <div key={j.id}>
                      <Link
                        href={j.links[0].href}
                        onClick={closeNav}
                        className={`sidebar-link ${inJournal ? 'active' : ''}`}
                      >
                        <BuildingLibraryIcon className="h-4 w-4 flex-shrink-0" aria-hidden />
                        <span className="truncate" title={j.name}>{j.name}</span>
                      </Link>
                      {inJournal && (
                        <div className="mt-1 space-y-0.5">
                          {j.links.map((l) => {
                            const active = pathname.startsWith(l.href);
                            return (
                              <Link
                                key={l.href}
                                href={l.href}
                                onClick={closeNav}
                                aria-current={active ? 'page' : undefined}
                                className={`sidebar-sublink ${active ? 'active' : ''}`}
                              >
                                {t(`journal.sections.${l.label}`)}
                              </Link>
                            );
                          })}
                          {j.publicHref && (
                            <a
                              href={j.publicHref}
                              target="_blank"
                              rel="noreferrer"
                              className="sidebar-sublink gap-1.5"
                            >
                              {t('nav.publicPage')}
                              <ArrowTopRightOnSquareIcon className="h-3.5 w-3.5" aria-hidden />
                              <span className="sr-only">{t('common.opensInNewTab')}</span>
                            </a>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            ))}

            <div className="space-y-1">
              <p className="sidebar-section">{t('nav.aiTools')}</p>
              {aiToolItems.map((item) => (
                <NavLink key={item.href} item={item} pathname={pathname} onNavigate={closeNav} />
              ))}
            </div>

            {canConfigureJournals(user) && (
              <div className="space-y-1">
                <p className="sidebar-section">{t('nav.configure')}</p>
                {configureItems.map((item) => (
                  <NavLink key={item.href} item={item} pathname={pathname} onNavigate={closeNav} />
                ))}
              </div>
            )}
          </nav>

          <div className="border-t border-border px-3 py-2">
            <NavLink item={settingsItem} pathname={pathname} onNavigate={closeNav} />

            <div className="mt-1 flex items-start gap-2.5 rounded-md bg-surface-sunken px-2.5 py-2">
              <span
                aria-hidden
                className="flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-full bg-surface text-xs font-semibold text-text-muted ring-1 ring-border"
              >
                {initials}
              </span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium text-text">{user?.full_name}</p>
                <p className="truncate text-xs text-text-muted">{user?.email}</p>
                <ul aria-label={t('nav.yourRoles')} className="mt-1.5 flex flex-wrap gap-1">
                  {shownChips.map((c) => (
                    <li
                      key={c.role}
                      title={c.journals || undefined}
                      className="badge badge-neutral whitespace-nowrap"
                    >
                      {t(`roles.${c.role}`)}
                      {c.journals && <span className="sr-only">{t('nav.inJournals', { journals: c.journals })}</span>}
                    </li>
                  ))}
                  {hiddenCount > 0 && (
                    <li>
                      <button
                        type="button"
                        onClick={() => setShowAllRoles((v) => !v)}
                        aria-expanded={showAllRoles}
                        className="badge badge-neutral cursor-pointer hover:bg-surface-hover"
                      >
                        {showAllRoles ? t('nav.showLess') : t('nav.more', { count: hiddenCount })}
                      </button>
                    </li>
                  )}
                </ul>
              </div>
            </div>

            <div className="mt-1 flex items-center justify-between gap-2">
              <button
                type="button"
                onClick={handleLogout}
                className="sidebar-link flex-1 text-left"
              >
                <ArrowRightStartOnRectangleIcon className="h-4 w-4" aria-hidden />
                {t('nav.signOut')}
              </button>
              <p className="pr-3 text-xs tabular-nums text-text-muted">
                {t('nav.version', { version: process.env.APP_VERSION ?? '' })}
              </p>
            </div>
          </div>
        </aside>

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-border bg-bg/80 px-4 backdrop-blur lg:px-8">
            <button
              type="button"
              onClick={() => setNavOpen(true)}
              aria-label={t('nav.openMenu')}
              aria-controls="app-sidebar"
              aria-expanded={navOpen}
              className="btn-ghost p-2 lg:hidden"
            >
              <Bars3Icon className="h-5 w-5" aria-hidden />
            </button>
            <p className="min-w-0 flex-1 truncate text-sm font-medium text-text-muted">{crumb}</p>
            <div className="flex items-center gap-1">
              <ThemeToggle />
              <NotificationBell />
            </div>
          </header>
          <DemoBanner />
          {user && !user.is_verified && (
            // SPEC-identity R3: unverified accounts can use personal mode,
            // but not submit to a journal until the address is confirmed.
            <div
              role="status"
              className="notice notice-warning mx-4 mt-4 flex flex-wrap items-center justify-between gap-3 lg:mx-8"
            >
              <span>
                {t.rich('nav.confirmEmail', { email: user.email, strong: (chunks) => <strong>{chunks}</strong> })}
              </span>
              <ResendVerificationButton />
            </div>
          )}
          <main id="main" tabIndex={-1} className="min-w-0 flex-1 focus:outline-none">
            <ConfirmProvider>{children}</ConfirmProvider>
          </main>
        </div>
      </div>
    </QueryClientProvider>
  );
}
