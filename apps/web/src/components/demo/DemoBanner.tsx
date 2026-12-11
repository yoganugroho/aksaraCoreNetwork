'use client';

/**
 * The strip above every dashboard page on a public demo instance
 * (docs/design/demo-mode.md §6.2–6.3): it says this is a shared sandbox,
 * links the sample journal's public site, and switches between the demo
 * roles. Renders nothing elsewhere.
 */
import { useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useAuth } from '@/contexts/AuthContext';
import { activeDemoRole, type DemoRole } from '@/lib/demo';
import { enterDemo } from './enterDemo';
import { useDemoStatus } from './useDemoStatus';

export default function DemoBanner() {
  const t = useTranslations('demo');
  const demo = useDemoStatus();
  const { user } = useAuth();
  const [switching, setSwitching] = useState<DemoRole | null>(null);
  const [error, setError] = useState('');
  if (!demo.enabled) return null;

  const active = activeDemoRole(user?.email, demo.accounts);
  const journal = demo.sample_journal_short_name;

  const switchTo = async (role: DemoRole) => {
    if (role === active) return;
    setSwitching(role);
    setError('');
    const failed = await enterDemo(role);
    setError(failed === 'resetting' ? t('resetting') : t('failed'));
    setSwitching(null);
  };

  return (
    <div className="mx-4 mt-4 lg:mx-8">
      <div className="notice notice-info flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="badge badge-info">{t('badge')}</span>
          <span>{demo.resets_daily ? t('bannerResets') : t('bannerShared')}</span>
          {journal && (
            <Link href={`/j/${journal}`} className="link">{t('openSample')}</Link>
          )}
        </div>
        <div
          role="group"
          aria-label={t('switchRole')}
          aria-busy={switching !== null}
          className="flex flex-wrap gap-1 rounded-md bg-surface-sunken p-1"
        >
          {demo.accounts.map((a) => (
            <button
              key={a.role}
              type="button"
              onClick={() => switchTo(a.role)}
              aria-pressed={a.role === active}
              disabled={switching !== null}
              className={`rounded-md border px-3 py-1.5 text-sm font-medium transition-colors ${
                a.role === active
                  ? 'border-border bg-surface text-text'
                  : 'cursor-pointer border-transparent text-text-muted hover:text-text'
              }`}
            >
              {switching === a.role ? t('entering') : t(`roles.${a.role}.title`)}
            </button>
          ))}
        </div>
      </div>
      {error && (
        <div role="alert" className="notice notice-danger mt-2">
          {error}
        </div>
      )}
    </div>
  );
}
