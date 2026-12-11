'use client';

import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';

import { apiErrorMessage } from '@/lib/api';
import { poolIsOff } from '@/lib/pool';
import { poolApi } from '@/lib/pool-api';

/** SUPER_ADMIN: ARN's address for this install (tasks/pool-connector PC9). Hidden while the pool is off. */
export default function PoolSettingsCard() {
  const t = useTranslations('pool.admin');
  const [state, setState] = useState<'loading' | 'off' | 'ready'>('loading');
  const [url, setUrl] = useState('');
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    poolApi
      .settings()
      .then(({ data }) => {
        setUrl(data.arn_base_url ?? '');
        setState('ready');
      })
      .catch((err) => {
        if (poolIsOff(err)) setState('off');
        else {
          setError(apiErrorMessage(err, t('loadFailed')));
          setState('ready');
        }
      });
  }, [t]);

  if (state !== 'ready') return null;

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setSaved(false);
    setError('');
    try {
      setUrl((await poolApi.saveSettings(url.trim())).data.arn_base_url ?? '');
      setSaved(true);
    } catch (err) {
      setError(apiErrorMessage(err, t('saveFailed')));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card p-6 mt-6" aria-labelledby="pool-admin-title">
      <h2 id="pool-admin-title" className="font-semibold text-text mb-1">{t('title')}</h2>
      <p className="text-sm mb-4 text-text-muted">{t('intro')}</p>
      <form onSubmit={save} className="space-y-3">
        <div>
          <label htmlFor="arn-base-url" className="block text-sm font-medium text-text mb-1">{t('label')}</label>
          <input
            id="arn-base-url"
            type="url"
            required
            className="input-base w-full"
            placeholder="https://"
            value={url}
            onChange={(e) => {
              setUrl(e.target.value);
              setSaved(false);
            }}
            aria-describedby="arn-base-url-hint"
          />
          <p id="arn-base-url-hint" className="text-xs text-text-subtle mt-1">{t('hint')}</p>
        </div>
        <button type="submit" disabled={busy} className="btn-primary">
          {busy ? t('saving') : t('save')}
        </button>
      </form>
      <div aria-live="polite" className="mt-3 text-sm">
        {saved && <p className="text-success">{t('saved')}</p>}
        {error && <p role="alert" className="text-danger">{error}</p>}
      </div>
    </section>
  );
}
