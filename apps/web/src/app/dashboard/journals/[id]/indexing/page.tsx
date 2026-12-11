'use client';

/**
 * Indexing & distribution settings (tasks/indexing X13): DOI prefix and
 * pattern, Crossref depositor and login, the DOAJ key, auto-deposit toggles,
 * and the OAI-PMH address. Secrets are write-only: shown as set or not set,
 * and left alone on save unless replaced or cleared.
 */
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { ArrowLeftIcon } from '@heroicons/react/24/outline';
import PageHeader from '@/components/PageHeader';
import { useAuth } from '@/contexts/AuthContext';
import { API_URL, apiErrorMessage, journalSettingsApi, type JournalSettings } from '@/lib/api';
import { fieldErrors } from '@/lib/journal-settings';
import { canEditJournal } from '@/lib/journalAccess';
import {
  formFrom,
  oaiBaseUrl,
  oaiSet,
  updateFrom,
  type IndexingForm,
  type IndexingSettings,
  type SecretEdit,
} from '@/lib/indexing';
import { indexingApi } from '@/lib/indexing-api';

type LoadState = 'loading' | 'ready' | 'forbidden' | 'not-found' | 'error';

export default function IndexingPage() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const t = useTranslations('indexing.settings');
  const allowed = canEditJournal(user, id);

  const [journal, setJournal] = useState<JournalSettings | null>(null);
  const [saved, setSaved] = useState<IndexingSettings | null>(null);
  const [form, setForm] = useState<IndexingForm | null>(null);
  const [loadState, setLoadState] = useState<LoadState>('loading');
  const [loadError, setLoadError] = useState('');
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    try {
      const [j, s] = await Promise.all([journalSettingsApi.get(id), indexingApi.settings(id)]);
      setJournal(j.data);
      setSaved(s.data);
      setForm(formFrom(s.data));
      setLoadState('ready');
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 403) setLoadState('forbidden');
      else if (status === 404 || status === 422) setLoadState('not-found');
      else {
        setLoadError(apiErrorMessage(err, t('loadFailed')));
        setLoadState('error');
      }
    }
  }, [id, t]);

  useEffect(() => {
    if (!user) return;
    if (allowed) load();
    else setLoadState('forbidden');
  }, [user, allowed, load]);

  const save = async () => {
    if (!form) return;
    setSaving(true);
    setMessage(null);
    setErrors({});
    try {
      const res = await indexingApi.saveSettings(id, updateFrom(form));
      setSaved(res.data);
      setForm(formFrom(res.data));
      setMessage({ ok: true, text: t('saved') });
    } catch (err) {
      const byField = fieldErrors(err);
      setErrors(byField);
      setMessage({ ok: false, text: Object.keys(byField).length ? t('fixFields') : apiErrorMessage(err, t('saveFailed')) });
    } finally {
      setSaving(false);
    }
  };

  const backLink = (
    <Link href="/dashboard/journal-specs" className="btn-ghost inline-flex items-center gap-2 px-2 py-2 text-sm">
      <ArrowLeftIcon className="h-4 w-4" aria-hidden /> {t('back')}
    </Link>
  );

  if (loadState === 'loading') {
    return (
      <div className="page space-y-3" aria-busy="true" aria-label={t('loading')}>
        {[1, 2, 3].map((i) => (
          <div key={i} className="card p-5"><div className="skeleton h-16 w-full rounded" /></div>
        ))}
      </div>
    );
  }

  if (loadState !== 'ready' || !journal || !saved || !form) {
    const title = loadState === 'forbidden' ? t('forbiddenTitle') : loadState === 'not-found' ? t('notFoundTitle') : t('errorTitle');
    const text = loadState === 'forbidden' ? t('forbidden') : loadState === 'not-found' ? t('notFound') : loadError;
    return (
      <div className="page">
        {backLink}
        <div className="card mt-4 p-8 text-center">
          <p className="mb-1 font-medium text-text">{title}</p>
          <p role="alert" className="text-sm text-text-subtle">{text}</p>
          {loadState === 'error' && (
            <button type="button" onClick={() => { setLoadState('loading'); load(); }} className="btn-secondary mt-4 text-sm">
              {t('tryAgain')}
            </button>
          )}
        </div>
      </div>
    );
  }

  const set = <K extends keyof IndexingForm>(key: K, value: IndexingForm[K]) =>
    setForm((f) => (f ? { ...f, [key]: value } : f));

  const text = (key: keyof IndexingForm & keyof IndexingSettings, label: string, opts: { placeholder?: string; help?: string; type?: string; mono?: boolean } = {}) => (
    <div>
      <label htmlFor={key} className="label-base">{label}</label>
      <input
        id={key}
        type={opts.type ?? 'text'}
        className={`input-base w-full ${opts.mono ? 'font-mono' : ''}`}
        placeholder={opts.placeholder}
        value={form[key] as string}
        aria-invalid={errors[key] ? true : undefined}
        aria-describedby={errors[key] ? `${key}-error` : opts.help ? `${key}-help` : undefined}
        onChange={(e) => set(key, e.target.value)}
      />
      {errors[key] ? (
        <p id={`${key}-error`} className="mt-1 text-xs text-danger">{errors[key]}</p>
      ) : opts.help ? (
        <p id={`${key}-help`} className="mt-1 text-xs text-text-muted">{opts.help}</p>
      ) : null}
    </div>
  );

  const toggle = (key: 'crossref_auto_deposit' | 'doaj_auto_deposit', label: string, help: string) => (
    <label className="flex items-start gap-3">
      <input type="checkbox" className="mt-1" checked={form[key]} onChange={(e) => set(key, e.target.checked)} />
      <span>
        <span className="block text-sm font-medium text-text">{label}</span>
        <span className="block text-xs text-text-muted">{help}</span>
      </span>
    </label>
  );

  return (
    <div className="page">
      {backLink}
      <PageHeader
        className="mt-4 mb-6"
        eyebrow={journal.name}
        title={t('title')}
        description={t('description')}
      />

      <form className="space-y-6" onSubmit={(e) => { e.preventDefault(); save(); }}>
        <section aria-labelledby="oai-title" className="card space-y-3 p-6">
          <h2 id="oai-title" className="font-semibold text-text">{t('oai')}</h2>
          <p className="text-sm text-text-muted">
            {t.rich('oaiHelp', { set: oaiSet(journal.short_name), code: (c) => <code className="font-mono">{c}</code> })}
          </p>
          <CopyField id="oai-base-url" label={t('baseUrl')} value={oaiBaseUrl(API_URL)} />
        </section>

        <section aria-labelledby="doi-title" className="card space-y-4 p-6">
          <h2 id="doi-title" className="font-semibold text-text">{t('dois')}</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            {text('doi_prefix', t('doiPrefix'), { placeholder: '10.1234', mono: true, help: t('doiPrefixHelp') })}
            {text('doi_suffix_pattern', t('suffixPattern'), { mono: true, help: t('suffixPatternHelp') })}
          </div>
        </section>

        <section aria-labelledby="crossref-title" className="card space-y-4 p-6">
          <h2 id="crossref-title" className="font-semibold text-text">{t('crossref')}</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            {text('crossref_depositor_name', t('depositorName'), { help: t('depositorNameHelp') })}
            {text('crossref_depositor_email', t('depositorEmail'), { type: 'email' })}
            {text('crossref_username', t('username'))}
            <SecretField
              id="crossref_password"
              label={t('password')}
              isSet={saved.crossref_password_set}
              edit={form.crossref_password}
              error={errors.crossref_password}
              onEdit={(e) => set('crossref_password', e)}
            />
          </div>
          {toggle('crossref_auto_deposit', t('crossrefAuto'), t('crossrefAutoHelp'))}
        </section>

        <section aria-labelledby="doaj-title" className="card space-y-4 p-6">
          <h2 id="doaj-title" className="font-semibold text-text">{t('doaj')}</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <SecretField
              id="doaj_api_key"
              label={t('apiKey')}
              isSet={saved.doaj_api_key_set}
              edit={form.doaj_api_key}
              error={errors.doaj_api_key}
              onEdit={(e) => set('doaj_api_key', e)}
            />
          </div>
          {toggle('doaj_auto_deposit', t('doajAuto'), t('doajAutoHelp'))}
        </section>

        <div className="flex flex-wrap items-center gap-3">
          <button type="submit" className="btn-primary text-sm" disabled={saving}>
            {saving ? t('saving') : t('save')}
          </button>
          {message && (
            <p role="status" className={`text-sm ${message.ok ? 'text-success' : 'text-danger'}`}>{message.text}</p>
          )}
        </div>
      </form>
    </div>
  );
}

/** A write-only secret: set / not set, with Replace and Clear. */
function SecretField({
  id,
  label,
  isSet,
  edit,
  error,
  onEdit,
}: {
  id: string;
  label: string;
  isSet: boolean;
  edit: SecretEdit;
  error?: string;
  onEdit: (edit: SecretEdit) => void;
}) {
  const t = useTranslations('indexing.secret');
  const status = edit.kind === 'clear' ? t('willClear') : isSet ? t('set') : t('notSet');
  return (
    <div>
      <p id={`${id}-label`} className="label-base">{label}</p>
      {edit.kind === 'replace' ? (
        <div className="flex gap-2">
          <input
            id={id}
            type="password"
            autoComplete="new-password"
            aria-labelledby={`${id}-label`}
            className="input-base w-full font-mono"
            value={edit.value}
            autoFocus
            aria-invalid={error ? true : undefined}
            onChange={(e) => onEdit({ kind: 'replace', value: e.target.value })}
          />
          <button type="button" className="btn-ghost text-sm" onClick={() => onEdit({ kind: 'keep' })}>{t('cancel')}</button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <span className={`badge ${edit.kind === 'clear' ? 'badge-warning' : isSet ? 'badge-success' : 'badge-neutral'}`}>
            {status}
          </span>
          <button type="button" className="btn-secondary text-sm" onClick={() => onEdit({ kind: 'replace', value: '' })}>
            {isSet ? t('replace') : t('setButton')}
          </button>
          {isSet && edit.kind !== 'clear' && (
            <button type="button" className="btn-ghost text-sm" onClick={() => onEdit({ kind: 'clear' })}>{t('clear')}</button>
          )}
          {edit.kind === 'clear' && (
            <button type="button" className="btn-ghost text-sm" onClick={() => onEdit({ kind: 'keep' })}>{t('undo')}</button>
          )}
        </div>
      )}
      {error && <p className="mt-1 text-xs text-danger">{error}</p>}
    </div>
  );
}

function CopyField({ id, label, value }: { id: string; label: string; value: string }) {
  const t = useTranslations('indexing.copy');
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };
  return (
    <div>
      <label htmlFor={id} className="label-base">{label}</label>
      <div className="flex flex-col gap-2 sm:flex-row">
        <input id={id} readOnly className="input-base w-full font-mono" value={value} onFocus={(e) => e.target.select()} />
        <button type="button" className="btn-secondary text-sm" onClick={copy}>{copied ? t('copied') : t('copy')}</button>
      </div>
      <span role="status" className="sr-only">{copied ? t('copiedStatus') : ''}</span>
    </div>
  );
}
