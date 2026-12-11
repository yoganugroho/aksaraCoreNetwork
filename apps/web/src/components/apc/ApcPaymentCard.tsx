'use client';

import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';

import { apiErrorMessage } from '@/lib/api';
import {
  apcFieldErrors,
  currencyCodes,
  EMPTY_ACCOUNT,
  isValidSwift,
  MAX_BANK_ACCOUNTS,
  toDraft,
  toUpdate,
  type ApcDraft,
} from '@/lib/apc';
import { apcApi } from '@/lib/apc-api';

type AccountField = keyof typeof EMPTY_ACCOUNT;

function Field({
  id, label, value, onChange, error, hint, list, multiline = false, inputMode,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (v: string) => void;
  error?: string;
  hint?: string;
  list?: string;
  multiline?: boolean;
  inputMode?: 'decimal';
}) {
  const props = {
    id,
    value,
    'aria-invalid': Boolean(error),
    'aria-describedby': error ? `${id}-error` : undefined,
    className: 'input-base w-full',
  };
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-text mb-1">{label}</label>
      {multiline ? (
        <textarea {...props} rows={3} onChange={(e) => onChange(e.target.value)} />
      ) : (
        <input {...props} list={list} inputMode={inputMode} onChange={(e) => onChange(e.target.value)} />
      )}
      {hint && <p className="text-xs text-text-subtle mt-1">{hint}</p>}
      {error && <p id={`${id}-error`} role="alert" className="text-xs text-danger mt-1">{error}</p>}
    </div>
  );
}

/**
 * The journal's APC prices and how to pay them, shown on its public page.
 * Show-only: no payment is taken or tracked here.
 */
export default function ApcPaymentCard({ journalId }: { journalId: string }) {
  const t = useTranslations('journalSettings.apc');
  const [draft, setDraft] = useState<ApcDraft | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    apcApi
      .settings(journalId)
      .then(({ data }) => setDraft(toDraft(data)))
      .catch((err) => setError(apiErrorMessage(err, t('loadFailed'))));
  }, [journalId, t]);

  if (!draft) {
    return error ? <p role="alert" className="card p-6 mb-6 text-sm text-danger">{error}</p> : null;
  }

  const set = (k: Exclude<keyof ApcDraft, 'bank_accounts'>, v: string) => {
    setDraft({ ...draft, [k]: v });
    setSaved(false);
  };
  const setAccount = (i: number, k: AccountField, v: string) => {
    setDraft({ ...draft, bank_accounts: draft.bank_accounts.map((a, j) => (j === i ? { ...a, [k]: v } : a)) });
    setSaved(false);
  };
  const addAccount = () => {
    setDraft({ ...draft, bank_accounts: [...draft.bank_accounts, { ...EMPTY_ACCOUNT }] });
    setSaved(false);
  };
  const removeAccount = (i: number) => {
    setDraft({ ...draft, bank_accounts: draft.bank_accounts.filter((_, j) => j !== i) });
    setErrors({});
    setSaved(false);
  };

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const local: Record<string, string> = {};
    draft.bank_accounts.forEach((a, i) => {
      if (a.swift_bic.trim() && !isValidSwift(a.swift_bic)) local[`bank_accounts.${i}.swift_bic`] = t('swiftInvalid');
    });
    setErrors(local);
    if (Object.keys(local).length) return;
    setBusy(true);
    setError('');
    try {
      setDraft(toDraft((await apcApi.save(journalId, toUpdate(draft))).data));
      setSaved(true);
    } catch (err) {
      const byField = apcFieldErrors(err);
      setErrors(byField);
      setError(Object.keys(byField).length ? t('fixFields') : apiErrorMessage(err, t('saveFailed')));
    } finally {
      setBusy(false);
    }
  };

  const accountLabel = (k: AccountField) =>
    ({
      label: t('account.label'),
      bank_name: t('account.bank_name'),
      account_holder: t('account.account_holder'),
      account_number: t('account.account_number'),
      currency: t('account.currency'),
      swift_bic: t('account.swift_bic'),
    })[k];

  return (
    <section className="card p-6 mb-6" aria-labelledby="apc-title">
      <form onSubmit={save} className="space-y-5" noValidate>
        <div>
          <h2 id="apc-title" className="font-semibold text-text mb-1">{t('title')}</h2>
          <p className="text-sm text-text-muted">{t('intro')}</p>
        </div>

        <datalist id="apc-currencies">
          {currencyCodes().map((c) => <option key={c} value={c} />)}
        </datalist>

        <fieldset className="grid gap-4 sm:grid-cols-2">
          <legend className="text-sm font-semibold text-text mb-2">{t('localPrice')}</legend>
          <Field id="apc-local_amount" label={t('amount')} inputMode="decimal" value={draft.local_amount}
            onChange={(v) => set('local_amount', v)} error={errors.local_amount} />
          <Field id="apc-local_currency" label={t('currency')} list="apc-currencies" value={draft.local_currency}
            onChange={(v) => set('local_currency', v)} error={errors.local_currency} hint={t('localCurrencyHint')} />
        </fieldset>

        <fieldset className="grid gap-4 sm:grid-cols-2">
          <legend className="text-sm font-semibold text-text mb-2">{t('intlPrice')}</legend>
          <Field id="apc-intl_amount" label={t('amount')} inputMode="decimal" value={draft.intl_amount}
            onChange={(v) => set('intl_amount', v)} error={errors.intl_amount} />
          <Field id="apc-intl_currency" label={t('currency')} list="apc-currencies" value={draft.intl_currency}
            onChange={(v) => set('intl_currency', v)} error={errors.intl_currency} />
        </fieldset>

        <div className="space-y-4">
          <h3 className="text-sm font-semibold text-text">{t('bankAccounts')}</h3>
          {draft.bank_accounts.length === 0 && <p className="text-sm text-text-muted">{t('noAccounts')}</p>}
          {draft.bank_accounts.map((a, i) => (
            <fieldset key={i} className="rounded border border-border-subtle p-4 grid gap-4 sm:grid-cols-2">
              <legend className="px-1 text-sm font-medium text-text">{t('accountN', { n: i + 1 })}</legend>
              {(Object.keys(EMPTY_ACCOUNT) as AccountField[]).map((k) => (
                <Field key={k} id={`apc-account-${i}-${k}`} label={accountLabel(k)} value={a[k]}
                  list={k === 'currency' ? 'apc-currencies' : undefined}
                  hint={k === 'swift_bic' ? t('swiftHint') : k === 'label' ? t('labelHint') : undefined}
                  onChange={(v) => setAccount(i, k, v)} error={errors[`bank_accounts.${i}.${k}`]} />
              ))}
              <div className="sm:col-span-2">
                <button type="button" className="btn-ghost" onClick={() => removeAccount(i)}>{t('removeAccount')}</button>
              </div>
            </fieldset>
          ))}
          <button type="button" className="btn-secondary" disabled={draft.bank_accounts.length >= MAX_BANK_ACCOUNTS}
            onClick={addAccount}>
            {t('addAccount')}
          </button>
          {errors.bank_accounts && <p role="alert" className="text-xs text-danger">{errors.bank_accounts}</p>}
        </div>

        <Field id="apc-paypal" label={t('paypal')} value={draft.paypal} onChange={(v) => set('paypal', v)}
          error={errors.paypal} hint={t('paypalHint')} />
        <Field id="apc-note" label={t('note')} value={draft.note} onChange={(v) => set('note', v)}
          error={errors.note} hint={t('noteHint')} multiline />

        <div className="flex flex-wrap items-center gap-3">
          <button type="submit" disabled={busy} className="btn-primary">{busy ? t('saving') : t('save')}</button>
          <p aria-live="polite" className="text-sm">
            {saved && <span className="text-success">{t('saved')}</span>}
            {error && <span className="text-danger">{error}</span>}
          </p>
        </div>
      </form>
    </section>
  );
}
