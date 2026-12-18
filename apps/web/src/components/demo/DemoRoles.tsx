'use client';

/**
 * The demo roles to sign in as (docs/design/demo-mode.md §6.3): cards on the
 * Launchpad, a short list on /login. One click ends any current session and
 * signs in as that seeded account, then reloads the whole page, so nothing
 * cached from the previous role survives.
 */
import { useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useAuth } from '@/contexts/AuthContext';
import { activeDemoRole, type DemoAccount, type DemoRole } from '@/lib/demo';
import { enterDemo } from './enterDemo';

const POINTS = ['point1', 'point2', 'point3'] as const;

export default function DemoRoles({ accounts, variant }: { accounts: DemoAccount[]; variant: 'cards' | 'list' }) {
  const t = useTranslations('demo');
  const { user } = useAuth();
  const current = activeDemoRole(user?.email, accounts);
  const [entering, setEntering] = useState<DemoRole | null>(null);
  const [error, setError] = useState('');

  const enter = async (account: DemoAccount) => {
    setEntering(account.role);
    setError('');
    const failed = await enterDemo(account.role, new URLSearchParams(window.location.search).get('next'));
    setError(failed === 'resetting' ? t('resetting') : t('failed'));
    setEntering(null);
  };

  const action = (account: DemoAccount, className: string) => {
    const role = t(`roles.${account.role}.title`);
    if (current === account.role) {
      return (
        <Link href={account.landing_path} className={className}>
          {t('continue', { role })}
        </Link>
      );
    }
    return (
      <button
        type="button"
        onClick={() => enter(account)}
        disabled={entering !== null}
        className={className}
      >
        {entering === account.role ? t('entering') : t('enter', { role })}
      </button>
    );
  };

  return (
    <div aria-busy={entering !== null}>
      {variant === 'cards' ? (
        <ul className="stagger-children grid grid-cols-1 gap-4 lg:grid-cols-3">
          {accounts.map((a) => (
            <li key={a.role} className="card flex flex-col p-6">
              <h2 className="font-serif text-xl font-semibold text-text">{t(`roles.${a.role}.title`)}</h2>
              <p className="mt-1 text-sm text-text-muted">{t(`roles.${a.role}.summary`)}</p>
              <ul className="mt-4 flex-1 list-disc space-y-1.5 pl-5 text-sm text-text-muted">
                {POINTS.map((p) => (
                  <li key={p}>{t(`roles.${a.role}.${p}`)}</li>
                ))}
              </ul>
              <div className="mt-6">{action(a, 'btn-primary w-full')}</div>
            </li>
          ))}
        </ul>
      ) : (
        <ul className="space-y-2">
          {accounts.map((a) => (
            <li key={a.role}>{action(a, 'btn-secondary w-full')}</li>
          ))}
        </ul>
      )}
      {error && (
        <div role="alert" className="notice notice-danger mt-4">
          {error}
        </div>
      )}
    </div>
  );
}
