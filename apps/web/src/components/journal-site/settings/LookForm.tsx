'use client';

import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { useDates } from '@/i18n/hooks';
import { CheckCircleIcon, ExclamationTriangleIcon } from '@heroicons/react/24/outline';
import {
  apiErrorMessage,
  journalSettingsApi,
  type JournalSettings,
  type SiteFont,
  type SiteTemplate,
} from '@/lib/api';
import { fieldErrors } from '@/lib/journal-settings';
import { FONT_PAIRS } from '../fonts';
import { HEX_RE, lightContrast } from '../accent';

// Names and descriptions are siteSettings.look.templates.<id>
const TEMPLATES: readonly SiteTemplate[] = ['CLASSIC', 'COVER', 'MINIMAL'];

// Small layout sketches for the template cards (decorative).
function Sketch({ id }: { id: SiteTemplate }) {
  return (
    <span aria-hidden className="block h-14 overflow-hidden rounded border border-border bg-bg p-1.5">
      {id === 'COVER' ? (
        <span className="block h-6 rounded-sm bg-text/70" />
      ) : (
        <span className={`block h-2 rounded-sm bg-text/60 ${id === 'MINIMAL' ? 'w-1/2' : 'w-2/3'}`} />
      )}
      <span className="mt-1.5 flex gap-1">
        <span className="block h-4 flex-1 rounded-sm bg-border" />
        {id !== 'MINIMAL' && <span className="block h-4 w-1/4 rounded-sm bg-border" />}
      </span>
    </span>
  );
}

export type Look = { site_template: SiteTemplate; site_font: SiteFont; site_accent: string | null };

/** Template, font pair and accent colour, saved together through the settings PATCH. */
export default function LookForm({
  journalId,
  journalName,
  saved,
  canEdit,
  draft,
  onDraft,
  onSaved,
}: {
  journalId: string;
  journalName: string;
  saved: JournalSettings;
  canEdit: boolean;
  draft: Look;
  onDraft: (look: Look) => void;
  onSaved: (settings: JournalSettings) => void;
}) {
  const t = useTranslations('siteSettings');
  const { oneDecimal } = useDates();
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [hex, setHex] = useState(draft.site_accent ?? '');

  const set = (patch: Partial<Look>) => onDraft({ ...draft, ...patch });
  const setAccent = (value: string) => {
    setHex(value);
    if (value === '') set({ site_accent: null });
    else if (HEX_RE.test(value)) set({ site_accent: value.toLowerCase() });
  };

  const ratio = draft.site_accent ? lightContrast(draft.site_accent) : null;
  const dirty =
    draft.site_template !== saved.site_template ||
    draft.site_font !== saved.site_font ||
    draft.site_accent !== saved.site_accent;

  const save = async () => {
    setSaving(true);
    setErrors({});
    setMessage(null);
    try {
      const res = await journalSettingsApi.update(journalId, draft);
      onSaved(res.data);
      setMessage({ ok: true, text: t('saved') });
    } catch (err) {
      const byField = fieldErrors(err);
      setErrors(byField);
      setMessage({ ok: false, text: Object.keys(byField).length ? t('fixBelow') : apiErrorMessage(err, t('saveFailed')) });
    } finally {
      setSaving(false);
    }
  };

  return (
    <section aria-labelledby="look-title" className="card space-y-6 p-6">
      <h2 id="look-title" className="font-semibold text-text">{t('look.title')}</h2>

      <fieldset disabled={!canEdit}>
        <legend className="label-base">{t('look.template')}</legend>
        <div className="mt-2 grid gap-3 sm:grid-cols-3">
          {TEMPLATES.map((tpl) => (
            <label
              key={tpl}
              className={`cursor-pointer rounded-md border p-3 transition-colors has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring ${
                draft.site_template === tpl ? 'border-brand bg-brand/5' : 'border-border hover:bg-surface-hover'
              }`}
            >
              <input
                type="radio"
                name="site_template"
                value={tpl}
                checked={draft.site_template === tpl}
                onChange={() => set({ site_template: tpl })}
                className="sr-only"
              />
              <Sketch id={tpl} />
              <span className="mt-2 block text-sm font-medium text-text">{t(`look.templates.${tpl}.label`)}</span>
              <span className="block text-xs text-text-muted">{t(`look.templates.${tpl}.detail`)}</span>
            </label>
          ))}
        </div>
      </fieldset>

      <fieldset disabled={!canEdit}>
        <legend className="label-base">{t('look.fonts')}</legend>
        <div className="mt-2 space-y-2">
          {(Object.keys(FONT_PAIRS) as SiteFont[]).map((f) => (
            <label
              key={f}
              className={`flex cursor-pointer items-center gap-3 rounded-md border px-3 py-2 ${
                draft.site_font === f ? 'border-brand bg-brand/5' : 'border-border hover:bg-surface-hover'
              }`}
            >
              <input
                type="radio"
                name="site_font"
                value={f}
                checked={draft.site_font === f}
                onChange={() => set({ site_font: f })}
                className="accent-[var(--color-brand)]"
              />
              <span className={`journal-site min-w-0 flex-1 ${FONT_PAIRS[f].className}`}>
                <span className="block truncate font-serif text-lg text-text">{journalName}</span>
                <span className="block text-xs text-text-muted">{FONT_PAIRS[f].label}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      <div>
        <label htmlFor="site-accent-hex" className="label-base">{t('look.accent')}</label>
        <p id="site-accent-help" className="text-xs text-text-muted">{t('look.accentHelp')}</p>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <input
            type="color"
            aria-label={t('look.pick')}
            value={draft.site_accent ?? '#8a2b1d'}
            onChange={(e) => setAccent(e.target.value)}
            disabled={!canEdit}
            className="h-10 w-14 cursor-pointer rounded border border-border bg-surface p-1"
          />
          <input
            id="site-accent-hex"
            value={hex}
            onChange={(e) => setAccent(e.target.value.trim())}
            placeholder={t('look.platformDefault')}
            disabled={!canEdit}
            aria-describedby="site-accent-help site-accent-status"
            aria-invalid={Boolean(errors.site_accent) || undefined}
            className="input-base w-36 font-mono"
          />
          {canEdit && draft.site_accent && (
            <button type="button" onClick={() => setAccent('')} className="btn-ghost text-sm">
              {t('look.useDefault')}
            </button>
          )}
        </div>
        <p id="site-accent-status" role="status" className="mt-2 flex items-center gap-1.5 text-sm">
          {errors.site_accent ? (
            <span className="text-danger">{errors.site_accent}</span>
          ) : ratio === null ? (
            <span className="text-text-muted">{t('look.usingPlatform')}</span>
          ) : ratio >= 4.5 ? (
            <>
              <CheckCircleIcon className="h-4 w-4 text-success" aria-hidden />
              <span className="text-text-muted">{t('look.readable', { ratio: oneDecimal(ratio) })}</span>
            </>
          ) : (
            <>
              <ExclamationTriangleIcon className="h-4 w-4 text-warning" aria-hidden />
              <span className="text-warning">{t('look.tooLight', { ratio: oneDecimal(ratio) })}</span>
            </>
          )}
        </p>
      </div>

      {canEdit && (
        <div className="flex items-center gap-3">
          <button type="button" onClick={save} disabled={saving || !dirty} className="btn-primary text-sm">
            {saving ? t('saving') : t('look.save')}
          </button>
          {message && (
            <p role="status" className={`text-sm ${message.ok ? 'text-success' : 'text-danger'}`}>
              {message.text}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
