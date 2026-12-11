'use client';

import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage, journalSettingsApi, type JournalSettings } from '@/lib/api';
import { fieldErrors } from '@/lib/journal-settings';

/** The journal's addresses: the built-in one, and an optional domain of its own. */
export default function WebAddress({
  journalId,
  saved,
  canEdit,
  onSaved,
}: {
  journalId: string;
  saved: JournalSettings;
  canEdit: boolean;
  onSaved: (settings: JournalSettings) => void;
}) {
  const t = useTranslations('siteSettings');
  const [domain, setDomain] = useState(saved.custom_domain ?? '');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [saving, setSaving] = useState(false);
  const builtIn = `${typeof window === 'undefined' ? '' : window.location.origin}/j/${saved.short_name}`;
  const dirty = (domain.trim() || null) !== saved.custom_domain;

  const save = async () => {
    setSaving(true);
    setError('');
    setMessage('');
    try {
      const res = await journalSettingsApi.update(journalId, { custom_domain: domain.trim() || null });
      onSaved(res.data);
      setDomain(res.data.custom_domain ?? '');
      setMessage(t('saved'));
    } catch (err) {
      const byField = fieldErrors(err);
      setError(byField.custom_domain || apiErrorMessage(err, t('saveFailed')));
    } finally {
      setSaving(false);
    }
  };

  return (
    <section aria-labelledby="address-title" className="card space-y-4 p-6">
      <h2 id="address-title" className="font-semibold text-text">{t('address.title')}</h2>

      <div>
        <p className="label-base">{t('address.builtIn')}</p>
        <a href={`/j/${saved.short_name}`} target="_blank" rel="noreferrer" className="link break-all text-sm">
          {builtIn}
          <span className="sr-only"> {t('newTab')}</span>
        </a>
        <p className="mt-1 text-xs text-text-muted">{t('address.builtInHelp')}</p>
      </div>

      <div>
        <label htmlFor="custom-domain" className="label-base">{t('address.domain')}</label>
        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            id="custom-domain"
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
            placeholder="journal.university.edu"
            inputMode="url"
            autoCapitalize="none"
            spellCheck={false}
            disabled={!canEdit}
            aria-invalid={Boolean(error) || undefined}
            aria-describedby={`custom-domain-help${error ? ' custom-domain-error' : ''}`}
            className="input-base flex-1 font-mono"
          />
          {canEdit && (
            <button type="button" onClick={save} disabled={saving || !dirty} className="btn-primary text-sm">
              {saving ? t('saving') : t('address.save')}
            </button>
          )}
        </div>
        <p id="custom-domain-help" className="mt-1 text-xs text-text-muted">{t('address.domainHelp')}</p>
        {error && <p id="custom-domain-error" role="alert" className="mt-1 text-sm text-danger">{error}</p>}
        {message && <p role="status" className="mt-1 text-sm text-success">{message}</p>}
      </div>

      <div className="rounded-md bg-surface-sunken p-4 text-sm text-text">
        <p className="font-medium">{t('address.howTo')}</p>
        <ol className="mt-2 list-decimal space-y-1 pl-5 text-text-muted">
          <li>{t.rich('address.step1', { mono: (c) => <span className="font-mono">{c}</span> })}</li>
          <li>{t('address.step2')}</li>
          <li>{t('address.step3')}</li>
        </ol>
        <p className="mt-3 text-xs text-text-subtle">{t('address.note')}</p>
      </div>
    </section>
  );
}
