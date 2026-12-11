'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useLocale, useTranslations } from 'next-intl';
import { useAuth } from '@/contexts/AuthContext';
import { apiErrorMessage, authApi } from '@/lib/api';
import { i18nApi, type PackSummary } from '@/lib/i18n-api';
import { uiLanguageCookie } from '@/i18n/locale';

/** The person's interface language: English or an installed pack (tasks/web-i18n L4). */
export default function LanguageCard() {
  const t = useTranslations('settings.language');
  const locale = useLocale();
  const router = useRouter();
  const { user, refresh } = useAuth();
  const [packs, setPacks] = useState<PackSummary[] | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    i18nApi
      .packs()
      .then(({ data }) => setPacks(data))
      .catch(() => setPacks([]));
  }, []);

  const choose = async (value: string) => {
    setSaving(true);
    setError('');
    try {
      const { data } = await authApi.setUiLanguage(value === 'en' ? null : value);
      document.cookie = uiLanguageCookie(data.ui_language);
      await refresh();
      router.refresh(); // the server renders the next view in the new language
    } catch (err) {
      setError(apiErrorMessage(err, t('failed')));
    } finally {
      setSaving(false);
    }
  };

  const names = new Intl.DisplayNames([locale], { type: 'language' });
  return (
    <section aria-labelledby="language-title" className="card mt-6 p-6">
      <h2 id="language-title" className="font-semibold text-text">{t('title')}</h2>
      <p className="mt-1 text-sm text-text-muted">{t('help')}</p>
      <label htmlFor="ui-language" className="label-base mt-4">{t('label')}</label>
      <select
        id="ui-language"
        className="input-base max-w-xs"
        value={user?.ui_language ?? 'en'}
        disabled={saving || packs === null}
        onChange={(e) => choose(e.target.value)}
      >
        <option value="en">English</option>
        {(packs ?? []).map((p) => (
          <option key={p.locale} value={p.locale}>
            {p.name} ({names.of(p.locale) ?? p.locale})
          </option>
        ))}
      </select>
      {packs?.length === 0 && <p className="mt-2 text-xs text-text-muted">{t('none')}</p>}
      {error && <p role="alert" className="mt-2 text-sm text-danger">{error}</p>}
    </section>
  );
}
