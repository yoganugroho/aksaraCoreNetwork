'use client';

import PageHeader from '@/components/PageHeader';
import { Suspense, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import { useAuth } from '@/contexts/AuthContext';
import OrcidButton from '@/components/OrcidButton';
import TestEmailCard from '@/components/TestEmailCard';
import AccountDataCard from '@/components/AccountDataCard';
import PoolSettingsCard from '@/components/pool/PoolSettingsCard';
import PublisherSettingsCard from '@/components/publisher/PublisherSettingsCard';
import LanguageCard from '@/components/i18n/LanguageCard';
import LanguagePacksCard from '@/components/i18n/LanguagePacksCard';
import { apiErrorMessage, isSuperAdmin, orcidApi } from '@/lib/api';
import { useTranslations } from 'next-intl';
import { orcidMessage } from '@/lib/orcid';

// After linking (?orcid=linked, taken or failed).
function OrcidNotice() {
  const t = useTranslations('orcid');
  const m = orcidMessage(useSearchParams().get('orcid'));
  if (!m) return null;
  return (
    <div role={m.tone === 'danger' ? 'alert' : 'status'} className={`notice notice-${m.tone} mb-6`}>
      {t(m.outcome)}
    </div>
  );
}

function OrcidRow() {
  const { user, refresh } = useAuth();
  const t = useTranslations('settings.orcid');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const unlink = async () => {
    setBusy(true);
    setError('');
    try {
      await orcidApi.unlink();
      await refresh();
    } catch (err) {
      setError(apiErrorMessage(err, t('unlinkFailed')));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-1 pt-3 sm:flex-row sm:items-center sm:gap-4">
      <dt className="w-28 flex-shrink-0 text-text-muted">{t('label')}</dt>
      <dd className="flex flex-1 flex-wrap items-center gap-3 text-text">
        {user?.orcid_id ? (
          <>
            <span className="font-mono">{user.orcid_id}</span>
            <button type="button" onClick={unlink} disabled={busy} className="btn-ghost text-sm">
              {busy ? t('unlinking') : t('unlink')}
            </button>
          </>
        ) : (
          <>
            <span className="text-text-muted">{t('notLinked')}</span>
            <OrcidButton label={t('link')} className="btn-secondary text-sm" />
          </>
        )}
        {error && <span role="alert" className="text-sm text-danger">{error}</span>}
      </dd>
    </div>
  );
}

export default function SettingsPage() {
  const { user } = useAuth();
  const t = useTranslations('settings');
  const [packChanges, setPackChanges] = useState(0);

  return (
    <div className="page-narrow">
      <PageHeader className="mb-8" eyebrow={t('eyebrow')} title={t('title')} description={t('description')} />

      <Suspense fallback={null}>
        <OrcidNotice />
      </Suspense>

      <div className="card p-6">
        <dl className="divide-y divide-border-subtle text-sm">
          <div className="flex flex-col gap-1 pb-3 sm:flex-row sm:gap-4">
            <dt className="w-28 flex-shrink-0 text-text-muted">{t('name')}</dt>
            <dd className="text-text">{user?.full_name}</dd>
          </div>
          <div className="flex flex-col gap-1 py-3 sm:flex-row sm:gap-4">
            <dt className="w-28 flex-shrink-0 text-text-muted">{t('email')}</dt>
            <dd className="text-text break-all">{user?.email}</dd>
          </div>
          {user?.affiliation && (
            <div className="flex flex-col gap-1 py-3 sm:flex-row sm:gap-4">
              <dt className="w-28 flex-shrink-0 text-text-muted">{t('affiliation')}</dt>
              <dd className="text-text">{user.affiliation}</dd>
            </div>
          )}
          <OrcidRow />
        </dl>
        <p className="text-xs mt-6 text-text-muted">
          {t('notEditable')}
        </p>
      </div>

      {/* A new key loads the language list again */}
      <LanguageCard key={packChanges} />
      {isSuperAdmin(user) && <LanguagePacksCard onChange={() => setPackChanges((n) => n + 1)} />}
      {isSuperAdmin(user) && <TestEmailCard />}
      {isSuperAdmin(user) && <PoolSettingsCard />}
      {isSuperAdmin(user) && <PublisherSettingsCard />}
      <AccountDataCard />
    </div>
  );
}
