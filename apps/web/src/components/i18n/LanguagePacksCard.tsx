'use client';

import { useCallback, useEffect, useState } from 'react';
import { useFormatter, useTranslations } from 'next-intl';
import { i18nApi, type InstallResult, type InstalledPack } from '@/lib/i18n-api';

type Problem = { field: string; message: string };

/** Installed language packs, for a super admin: install from a file, remove (tasks/web-i18n L4).
 * `onChange` runs after either, so the language choice can follow. */
export default function LanguagePacksCard({ onChange }: { onChange: () => void }) {
  const t = useTranslations('settings.packs');
  const format = useFormatter();
  const [packs, setPacks] = useState<InstalledPack[]>([]);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<InstallResult | null>(null);
  const [problems, setProblems] = useState<Problem[]>([]);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      setPacks((await i18nApi.installed()).data);
    } catch {
      setError(t('loadFailed'));
    }
  }, [t]);

  useEffect(() => {
    load();
  }, [load]);

  const install = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true);
    setResult(null);
    setProblems([]);
    setError('');
    try {
      setResult((await i18nApi.install(await file.text())).data);
      onChange();
      await load();
    } catch (err) {
      const r = (err as { response?: { status?: number; data?: { detail?: { errors?: Problem[]; detail?: string } } } })
        ?.response;
      if (r?.status === 413) setError(t('tooBig'));
      else if (r?.data?.detail?.errors?.length) setProblems(r.data.detail.errors);
      else setError(r?.data?.detail?.detail ?? t('installFailed'));
    } finally {
      setBusy(false);
    }
  };

  const remove = async (locale: string) => {
    setBusy(true);
    setError('');
    try {
      await i18nApi.remove(locale);
      onChange();
      await load();
    } catch {
      setError(t('removeFailed'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="packs-title" className="card mt-6 space-y-4 p-6">
      <div>
        <h2 id="packs-title" className="font-semibold text-text">{t('title')}</h2>
        <p className="mt-1 text-sm text-text-muted">{t('help')}</p>
      </div>

      {packs.length === 0 ? (
        <p className="text-sm text-text-muted">{t('none')}</p>
      ) : (
        <ul className="divide-y divide-border-subtle text-sm">
          {packs.map((p) => (
            <li key={p.locale} className="flex flex-wrap items-center gap-3 py-2">
              <span className="font-medium text-text">{p.name}</span>
              <span className="font-mono text-text-muted">{p.locale}</span>
              <span className="text-text-muted">{t('version', { version: p.version })}</span>
              <span className="text-text-muted">
                {t('coverage', { percent: format.number(p.coverage, { style: 'percent' }), translated: p.translated, total: p.total })}
              </span>
              <button type="button" className="btn-ghost ml-auto text-sm" disabled={busy} onClick={() => remove(p.locale)}>
                {t('remove')}
              </button>
            </li>
          ))}
        </ul>
      )}

      <div>
        <label htmlFor="pack-file" className="label-base">{t('install')}</label>
        <input
          id="pack-file"
          type="file"
          accept=".json,application/json"
          className="input-base w-full"
          disabled={busy}
          onChange={(e) => {
            install(e.target.files?.[0]);
            e.target.value = '';
          }}
        />
      </div>

      {result && (
        <p role="status" className="text-sm text-success">
          {t('installed', { name: result.name, translated: result.translated, total: result.total })}
          {result.dropped.length > 0 && ` ${t('dropped', { count: result.dropped.length })}`}
        </p>
      )}
      {problems.length > 0 && (
        <div role="alert" className="text-sm text-danger">
          <p>{t('refused', { count: problems.length })}</p>
          <ul className="mt-1 list-disc pl-5">
            {problems.slice(0, 20).map((p, i) => (
              <li key={i}>{p.message}</li>
            ))}
          </ul>
        </div>
      )}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </section>
  );
}
