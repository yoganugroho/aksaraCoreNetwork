'use client';

import { useId, useState } from 'react';
import { useTranslations } from 'next-intl';
import {
  apiErrorMessage,
  journalSiteApi,
  type BoardMember,
  type BoardMemberWrite,
  type SiteView,
} from '@/lib/api';
import { fieldErrors } from '@/lib/journal-settings';

type Errors = Record<string, string>;

export function Field({
  id,
  label,
  error,
  hint,
  ...input
}: { id: string; label: string; error?: string; hint?: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  const describedBy = [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(' ') || undefined;
  return (
    <div>
      <label htmlFor={id} className="label-base">{label}</label>
      <input id={id} aria-invalid={Boolean(error) || undefined} aria-describedby={describedBy} className="input-base" {...input} />
      {hint && <p id={`${id}-hint`} className="mt-1 text-xs text-text-muted">{hint}</p>}
      {error && <p id={`${id}-error`} className="mt-1 text-sm text-danger">{error}</p>}
    </div>
  );
}

/** Add or edit one board entry, with an optional photo. */
export default function MemberForm({
  journalId,
  member,
  onDone,
  onCancel,
}: {
  journalId: string;
  member: BoardMember | null;
  onDone: (view: SiteView) => void;
  onCancel: () => void;
}) {
  const t = useTranslations('siteSettings');
  const id = useId();
  const [form, setForm] = useState<BoardMemberWrite>({
    name: member?.name ?? '',
    title: member?.title ?? '',
    affiliation: member?.affiliation ?? '',
    orcid_ref: member?.orcid_ref ?? '',
    photo_asset_id: member?.photo_asset_id ?? null,
  });
  const [photoName, setPhotoName] = useState(member?.photo ? t('memberForm.currentPhoto') : '');
  const [errors, setErrors] = useState<Errors>({});
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  // A photo uploaded in this form but not saved yet; deleted if abandoned.
  const [fresh, setFresh] = useState<string | null>(null);
  const discardFresh = () => {
    if (fresh) journalSiteApi.removeAsset(journalId, fresh).catch(() => {});
    setFresh(null);
  };

  const set = (patch: Partial<BoardMemberWrite>) => setForm((f) => ({ ...f, ...patch }));

  const uploadPhoto = async (file: File) => {
    setBusy(true);
    setErrors((e) => ({ ...e, photo_asset_id: '' }));
    try {
      const res = await journalSiteApi.upload(journalId, 'BOARD_PHOTO', file);
      discardFresh();
      setFresh(res.data.id);
      set({ photo_asset_id: res.data.id });
      setPhotoName(file.name);
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      setErrors((e) => ({
        ...e,
        photo_asset_id:
          status === 413 ? t('memberForm.tooLarge') : status === 415 ? t('memberForm.wrongType') : apiErrorMessage(err, t('uploadFailed')),
      }));
    } finally {
      setBusy(false);
    }
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErrors({});
    setMessage('');
    try {
      const body = { ...form, orcid_ref: form.orcid_ref || null };
      const res = member
        ? await journalSiteApi.updateMember(journalId, member.id, body)
        : await journalSiteApi.addMember(journalId, body);
      setFresh(null); // saved: the board owns it now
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
    <form onSubmit={submit} className="space-y-4 rounded-md border border-border bg-surface-sunken p-4" aria-label={member ? t('edit', { name: member.name }) : t('memberForm.addLabel')}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field id={`${id}-name`} label={t('memberForm.name')} required maxLength={120} value={form.name} onChange={(e) => set({ name: e.target.value })} error={errors.name} autoFocus />
        <Field id={`${id}-title`} label={t('memberForm.role')} maxLength={120} placeholder={t('memberForm.rolePlaceholder')} value={form.title ?? ''} onChange={(e) => set({ title: e.target.value })} error={errors.title} />
        <Field id={`${id}-aff`} label={t('memberForm.affiliation')} maxLength={255} value={form.affiliation ?? ''} onChange={(e) => set({ affiliation: e.target.value })} error={errors.affiliation} />
        <Field id={`${id}-orcid`} label={t('memberForm.orcid')} hint={t('memberForm.orcidHint')} value={form.orcid_ref ?? ''} onChange={(e) => set({ orcid_ref: e.target.value })} error={errors.orcid_ref} />
      </div>
      <div>
        <label htmlFor={`${id}-photo`} className="label-base">{t('memberForm.photo')}</label>
        <input
          id={`${id}-photo`}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          onChange={(e) => e.target.files?.[0] && uploadPhoto(e.target.files[0])}
          aria-describedby={`${id}-photo-hint`}
          className="block text-sm text-text-muted file:mr-3 file:rounded-md file:border file:border-border file:bg-surface file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-text"
        />
        <p id={`${id}-photo-hint`} className="mt-1 text-xs text-text-muted">
          {photoName ? t('memberForm.attached', { name: photoName }) : ''}{t('memberForm.photoHint')}
        </p>
        {form.photo_asset_id && (
          <button type="button" onClick={() => { discardFresh(); set({ photo_asset_id: null }); setPhotoName(''); }} className="btn-ghost mt-1 text-sm">
            {t('memberForm.removePhoto')}
          </button>
        )}
        {errors.photo_asset_id && <p className="mt-1 text-sm text-danger">{errors.photo_asset_id}</p>}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="submit" disabled={busy} className="btn-primary text-sm">
          {busy ? t('saving') : member ? t('memberForm.saveChanges') : t('memberForm.add')}
        </button>
        <button type="button" onClick={() => { discardFresh(); onCancel(); }} className="btn-ghost text-sm">{t('cancel')}</button>
        {message && <p role="alert" className="text-sm text-danger">{message}</p>}
      </div>
    </form>
  );
}
