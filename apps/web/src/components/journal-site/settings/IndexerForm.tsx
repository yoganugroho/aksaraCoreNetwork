'use client';

import { useId, useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage, journalSiteApi, type Indexer, type IndexerWrite, type SiteView } from '@/lib/api';
import { parseBadgeEmbed } from '@/lib/badge-embed';
import { fieldErrors } from '@/lib/journal-settings';
import { Field } from './MemberForm';

type Errors = Record<string, string>;

/** Add or edit one "Indexed in" badge: name, link, an optional logo and an optional live badge. */
export default function IndexerForm({
  journalId,
  indexer,
  onDone,
  onCancel,
}: {
  journalId: string;
  indexer: Indexer | null;
  onDone: (view: SiteView) => void;
  onCancel: () => void;
}) {
  const t = useTranslations('siteSettings');
  const id = useId();
  const [form, setForm] = useState<IndexerWrite>({
    name: indexer?.name ?? '',
    url: indexer?.url ?? '',
    logo_asset_id: indexer?.logo_asset_id ?? null,
    badge_url: indexer?.badge_url ?? null,
  });
  const [embed, setEmbed] = useState('');
  const [logoName, setLogoName] = useState(indexer?.logo ? t('indexerForm.currentLogo') : '');
  const [errors, setErrors] = useState<Errors>({});
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  // A logo uploaded in this form but not saved yet; deleted if abandoned.
  const [fresh, setFresh] = useState<string | null>(null);
  const discardFresh = () => {
    if (fresh) journalSiteApi.removeAsset(journalId, fresh).catch(() => {});
    setFresh(null);
  };

  const set = (patch: Partial<IndexerWrite>) => setForm((f) => ({ ...f, ...patch }));

  const uploadLogo = async (file: File) => {
    setBusy(true);
    setErrors((e) => ({ ...e, logo_asset_id: '' }));
    try {
      const res = await journalSiteApi.upload(journalId, 'INDEXER_LOGO', file);
      discardFresh();
      setFresh(res.data.id);
      set({ logo_asset_id: res.data.id });
      setLogoName(file.name);
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      setErrors((e) => ({
        ...e,
        logo_asset_id:
          status === 413 ? t('indexerForm.tooLarge') : status === 415 ? t('indexerForm.wrongType') : apiErrorMessage(err, t('uploadFailed')),
      }));
    } finally {
      setBusy(false);
    }
  };

  // Keep only the snippet's image URL (and its link when none is typed yet); never the HTML.
  const pasteEmbed = (text: string) => {
    setEmbed(text);
    if (!text.trim()) return setErrors((e) => ({ ...e, badge_url: '' }));
    const parsed = parseBadgeEmbed(text);
    if ('error' in parsed) {
      setErrors((e) => ({ ...e, badge_url: parsed.error === 'host' ? t('indexerForm.badgeHost') : t('indexerForm.badgeNotFound') }));
      return;
    }
    setErrors((e) => ({ ...e, badge_url: '' }));
    setForm((f) => ({ ...f, badge_url: parsed.badgeUrl, url: f.url.trim() ? f.url : (parsed.link ?? f.url) }));
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErrors({});
    setMessage('');
    try {
      const res = indexer
        ? await journalSiteApi.updateIndexer(journalId, indexer.id, form)
        : await journalSiteApi.addIndexer(journalId, form);
      setFresh(null); // saved: the entry owns it now
      onDone(res.data);
    } catch (err) {
      const byField = fieldErrors(err);
      setErrors(byField);
      setMessage(Object.keys(byField).length ? t('fixBelow') : apiErrorMessage(err, t('saveFailed')));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-4 rounded-md border border-border bg-surface-sunken p-4" aria-label={indexer ? t('edit', { name: indexer.name }) : t('indexerForm.addLabel')}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field id={`${id}-name`} label={t('indexerForm.name')} required maxLength={80} placeholder="DOAJ" value={form.name} onChange={(e) => set({ name: e.target.value })} error={errors.name} autoFocus />
        <Field
          id={`${id}-url`}
          label={t('indexerForm.link')}
          type="url"
          required
          maxLength={500}
          placeholder="https://doaj.org/toc/…"
          hint={t('indexerForm.linkHint')}
          value={form.url}
          onChange={(e) => set({ url: e.target.value })}
          error={errors.url}
        />
      </div>
      <div>
        <label htmlFor={`${id}-logo`} className="label-base">{t('indexerForm.logo')}</label>
        <input
          id={`${id}-logo`}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          onChange={(e) => e.target.files?.[0] && uploadLogo(e.target.files[0])}
          aria-describedby={`${id}-logo-hint`}
          className="block text-sm text-text-muted file:mr-3 file:rounded-md file:border file:border-border file:bg-surface file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-text"
        />
        <p id={`${id}-logo-hint`} className="mt-1 text-xs text-text-muted">
          {logoName ? t('indexerForm.attached', { name: logoName }) : ''}{t('indexerForm.logoHint')}
        </p>
        {form.logo_asset_id && (
          <button type="button" onClick={() => { discardFresh(); set({ logo_asset_id: null }); setLogoName(''); }} className="btn-ghost mt-1 text-sm">
            {t('indexerForm.removeLogo')}
          </button>
        )}
        {errors.logo_asset_id && <p className="mt-1 text-sm text-danger">{errors.logo_asset_id}</p>}
      </div>
      <div>
        <label htmlFor={`${id}-badge`} className="label-base">{t('indexerForm.badge')}</label>
        <textarea
          id={`${id}-badge`}
          rows={3}
          value={embed}
          onChange={(e) => pasteEmbed(e.target.value)}
          placeholder={'<a href="https://…"><img src="https://…"></a>'}
          aria-invalid={Boolean(errors.badge_url) || undefined}
          aria-describedby={`${id}-badge-hint${errors.badge_url ? ` ${id}-badge-error` : ''}`}
          className="input-base w-full font-mono text-xs"
        />
        <p id={`${id}-badge-hint`} className="mt-1 text-xs text-text-muted">{t('indexerForm.badgeHint')}</p>
        {errors.badge_url && <p id={`${id}-badge-error`} className="mt-1 text-sm text-danger">{errors.badge_url}</p>}
        {form.badge_url && (
          <div className="mt-3 flex flex-wrap items-end gap-3">
            {/* eslint-disable-next-line @next/next/no-img-element -- hotlinked provider badge */}
            <img src={form.badge_url} alt={t('indexerForm.badgePreview')} referrerPolicy="no-referrer" className="h-auto max-h-48 max-w-full rounded-sm border border-border-subtle" />
            <button type="button" onClick={() => { set({ badge_url: null }); setEmbed(''); }} className="btn-ghost text-sm">
              {t('indexerForm.removeBadge')}
            </button>
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="submit" disabled={busy} className="btn-primary text-sm">
          {busy ? t('saving') : indexer ? t('indexerForm.saveChanges') : t('indexerForm.add')}
        </button>
        <button type="button" onClick={() => { discardFresh(); onCancel(); }} className="btn-ghost text-sm">{t('cancel')}</button>
        {message && <p role="alert" className="text-sm text-danger">{message}</p>}
      </div>
    </form>
  );
}
