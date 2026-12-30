'use client';

import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage, publisherApi, type HomePage, type Publisher, type PublisherImage } from '@/lib/api';
import { fieldErrors } from '@/lib/journal-settings';
import { HEX_RE } from '@/components/journal-site/accent';
import ImageTips from '@/components/journal-site/ImageTips';
import SiteImage from '@/components/journal-site/SiteImage';

type Draft = {
  name: string;
  about: string;
  contact_email: string;
  website_url: string;
  address: string;
  whatsapp: string;
  accent: string;
  home_page: HomePage;
};

const HOME_PAGES: readonly HomePage[] = ['MARKETING', 'PORTAL'];

function toDraft(p: Publisher): Draft {
  return {
    name: p.name ?? '',
    about: p.about ?? '',
    contact_email: p.contact_email ?? '',
    website_url: p.website_url ?? '',
    address: p.address ?? '',
    whatsapp: p.whatsapp ? `+${p.whatsapp}` : '',
    accent: p.accent ?? '',
    home_page: p.home_page,
  };
}

/** SUPER_ADMIN: the publisher portal's details, its logo and cover, and what `/` shows. */
export default function PublisherSettingsCard() {
  const t = useTranslations('publisher.admin');
  const [saved, setSaved] = useState<Publisher | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [loadError, setLoadError] = useState('');
  const [busy, setBusy] = useState<'save' | PublisherImage | null>(null);

  useEffect(() => {
    publisherApi
      .get()
      .then(({ data }) => {
        setSaved(data);
        setDraft(toDraft(data));
      })
      .catch((err) => setLoadError(apiErrorMessage(err, t('loadFailed'))));
  }, [t]);

  if (loadError) {
    return (
      <section className="card mt-6 p-6" aria-labelledby="publisher-admin-title">
        <h2 id="publisher-admin-title" className="mb-1 font-semibold text-text">{t('title')}</h2>
        <p role="alert" className="text-sm text-danger">{loadError}</p>
      </section>
    );
  }
  if (!draft || !saved) return null;

  const set = (patch: Partial<Draft>) => {
    setDraft({ ...draft, ...patch });
    setMessage(null);
  };

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy('save');
    setErrors({});
    setMessage(null);
    try {
      const { data } = await publisherApi.update({ ...draft, accent: draft.accent || null });
      setSaved(data);
      setDraft(toDraft(data));
      setMessage({ ok: true, text: t('saved') });
    } catch (err) {
      const byField = fieldErrors(err);
      setErrors(byField);
      setMessage({ ok: false, text: Object.values(byField)[0] ?? apiErrorMessage(err, t('saveFailed')) });
    } finally {
      setBusy(null);
    }
  };

  const imageAction = async (name: PublisherImage, run: () => Promise<{ data: Publisher }>) => {
    setBusy(name);
    setErrors({});
    setMessage(null);
    try {
      const { data } = await run();
      setSaved(data);
    } catch (err) {
      const byField = fieldErrors(err);
      setErrors(byField);
      setMessage({ ok: false, text: byField.file ?? apiErrorMessage(err, t('uploadFailed')) });
    } finally {
      setBusy(null);
    }
  };

  const field = (id: keyof Draft, label: string, type = 'text', help?: string) => (
    <div>
      <label htmlFor={`publisher-${id}`} className="label-base">{label}</label>
      <input
        id={`publisher-${id}`}
        type={type}
        className="input-base w-full"
        value={draft[id]}
        onChange={(e) => set({ [id]: e.target.value })}
        aria-invalid={errors[id] ? true : undefined}
        aria-describedby={[help && `publisher-${id}-help`, errors[id] && `publisher-${id}-error`].filter(Boolean).join(' ') || undefined}
      />
      {help && <p id={`publisher-${id}-help`} className="mt-1 text-xs text-text-subtle">{help}</p>}
      {errors[id] && <p id={`publisher-${id}-error`} className="mt-1 text-xs text-danger">{errors[id]}</p>}
    </div>
  );

  const image = (name: PublisherImage) => (
    <div className="mb-6">
      <p className="label-base">{t(name)}</p>
      <div className="mt-2 flex flex-wrap items-center gap-4">
        <div
          className={`flex w-40 items-center justify-center overflow-hidden rounded-md border border-border bg-surface-sunken ${
            name === 'cover' ? 'h-24' : 'h-16 p-2'
          }`}
        >
          {saved[name] ? (
            <SiteImage
              image={saved[name]}
              alt=""
              className={name === 'cover' ? 'h-full w-full object-cover' : 'logo-plate max-h-full w-auto object-contain'}
            />
          ) : (
            <span className="text-xs text-text-subtle">{t(`${name}None`)}</span>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          <input
            id={`publisher-${name}`}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            className="peer sr-only"
            aria-describedby={`publisher-${name}-help`}
            disabled={busy !== null}
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = ''; // so the same file can be picked again
              if (file) imageAction(name, () => publisherApi.uploadImage(name, file));
            }}
          />
          <label
            htmlFor={`publisher-${name}`}
            className={`btn-secondary cursor-pointer text-sm peer-focus-visible:ring-2 peer-focus-visible:ring-ring ${busy ? 'pointer-events-none opacity-60' : ''}`}
          >
            {busy === name ? t('uploading') : saved[name] ? t(`${name}Replace`) : t(`${name}Upload`)}
          </label>
          {saved[name] && (
            <button
              type="button"
              className="btn-ghost text-sm"
              disabled={busy !== null}
              onClick={() => imageAction(name, () => publisherApi.removeImage(name))}
            >
              {t(`${name}Remove`)}
            </button>
          )}
        </div>
      </div>
      <p id={`publisher-${name}-help`} className="mt-1 text-xs text-text-subtle">{t(`${name}Help`)}</p>
      <ImageTips kind={name === 'cover' ? 'COVER' : 'LOGO'} />
    </div>
  );

  const accentValid = draft.accent === '' || HEX_RE.test(draft.accent);

  return (
    <section className="card mt-6 p-6" aria-labelledby="publisher-admin-title">
      <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="publisher-admin-title" className="font-semibold text-text">{t('title')}</h2>
        <a href="/journals" target="_blank" rel="noreferrer" className="link text-sm">
          {t('preview')}
        </a>
      </div>
      <p className="mb-6 text-sm text-text-muted">{t('intro')}</p>

      {image('logo')}
      {image('cover')}

      <form onSubmit={save} className="space-y-4">
        {field('name', t('name'))}
        <div>
          <label htmlFor="publisher-about" className="label-base">{t('about')}</label>
          <textarea
            id="publisher-about"
            rows={4}
            maxLength={2000}
            className="input-base w-full"
            value={draft.about}
            onChange={(e) => set({ about: e.target.value })}
            aria-invalid={errors.about ? true : undefined}
            aria-describedby="publisher-about-help"
          />
          <p id="publisher-about-help" className="mt-1 text-xs text-text-subtle">{errors.about ?? t('aboutHelp')}</p>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          {field('contact_email', t('contactEmail'), 'email')}
          {field('website_url', t('websiteUrl'), 'url', t('websiteHelp'))}
          {field('whatsapp', t('whatsapp'), 'tel', t('whatsappHelp'))}
          <div>
            <label htmlFor="publisher-address" className="label-base">{t('address')}</label>
            <textarea
              id="publisher-address"
              rows={3}
              maxLength={500}
              className="input-base w-full"
              value={draft.address}
              onChange={(e) => set({ address: e.target.value })}
              aria-invalid={errors.address ? true : undefined}
              aria-describedby="publisher-address-help"
            />
            <p id="publisher-address-help" className="mt-1 text-xs text-text-subtle">{errors.address ?? t('addressHelp')}</p>
          </div>
        </div>

        <div>
          <label htmlFor="publisher-accent" className="label-base">{t('accent')}</label>
          <p id="publisher-accent-help" className="text-xs text-text-subtle">{t('accentHelp')}</p>
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <input
              type="color"
              aria-label={t('accent')}
              value={accentValid && draft.accent ? draft.accent : '#8a2b1d'}
              onChange={(e) => set({ accent: e.target.value })}
              className="h-10 w-14 cursor-pointer rounded border border-border bg-surface p-1"
            />
            <input
              id="publisher-accent"
              className="input-base w-32 font-mono"
              placeholder="#1e3a5f"
              value={draft.accent}
              onChange={(e) => set({ accent: e.target.value.trim() })}
              aria-invalid={errors.accent || !accentValid ? true : undefined}
              aria-describedby="publisher-accent-help"
            />
            {draft.accent && (
              <button type="button" className="btn-ghost text-sm" onClick={() => set({ accent: '' })}>
                {t('accentClear')}
              </button>
            )}
          </div>
          {errors.accent && <p className="mt-1 text-xs text-danger">{errors.accent}</p>}
        </div>

        <fieldset>
          <legend className="label-base">{t('homePage')}</legend>
          <p className="text-xs text-text-subtle">{t('homePageHelp')}</p>
          <div className="mt-2 space-y-2">
            {HOME_PAGES.map((h) => (
              <label key={h} className="flex items-center gap-2 text-sm text-text">
                <input
                  type="radio"
                  name="publisher-home-page"
                  value={h}
                  checked={draft.home_page === h}
                  onChange={() => set({ home_page: h })}
                  className="accent-[var(--color-brand)]"
                />
                {t(`home.${h}`)}
              </label>
            ))}
          </div>
        </fieldset>

        <button type="submit" disabled={busy !== null || !accentValid} className="btn-primary">
          {busy === 'save' ? t('saving') : t('save')}
        </button>
      </form>

      <div aria-live="polite" className="mt-3 text-sm">
        {message && (
          <p role={message.ok ? undefined : 'alert'} className={message.ok ? 'text-success' : 'text-danger'}>
            {message.text}
          </p>
        )}
      </div>
    </section>
  );
}
