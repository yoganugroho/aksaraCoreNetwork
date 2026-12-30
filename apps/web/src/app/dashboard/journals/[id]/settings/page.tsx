'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useTranslations } from 'next-intl';
import PageHeader from '@/components/PageHeader';
import { ArrowLeftIcon } from '@heroicons/react/24/outline';
import {
  apiErrorMessage,
  JournalCatalog,
  JournalSettings,
  journalSettingsApi,
} from '@/lib/api';
import { canEditJournal } from '@/lib/journalAccess';
import {
  aiPolicySummary,
  fieldErrors,
  SectionId,
  SECTIONS,
  sectionPayload,
} from '@/lib/journal-settings';
import { useAuth } from '@/contexts/AuthContext';
import PoolConnectionCard from '@/components/pool/PoolConnectionCard';
import ApcPaymentCard from '@/components/apc/ApcPaymentCard';

type LoadState = 'loading' | 'ready' | 'forbidden' | 'not-found' | 'error';
type Errors = Record<string, string>;

// ── Small form pieces ─────────────────────────────────────────────────────

function FieldError({ field, errors }: { field: string; errors: Errors }) {
  if (!errors[field]) return null;
  return (
    <p id={`${field}-error`} role="alert" className="text-xs text-danger mt-1">
      {errors[field]}
    </p>
  );
}

function TextField({
  field, value, onChange, errors, disabled, hint, type = 'text', multiline = false,
}: {
  field: string;
  value: string | number | null;
  onChange: (v: string) => void;
  errors: Errors;
  disabled: boolean;
  hint?: string;
  type?: string;
  multiline?: boolean;
}) {
  const t = useTranslations('journalSettings.fields');
  const props = {
    id: field,
    value: value ?? '',
    disabled,
    'aria-invalid': Boolean(errors[field]),
    'aria-describedby': errors[field] ? `${field}-error` : undefined,
    className: 'input-base w-full',
  };
  return (
    <div>
      <label htmlFor={field} className="block text-sm font-medium text-text mb-1">{t(field)}</label>
      {multiline ? (
        <textarea
          {...props}
          rows={12} // where the browser can't size the box to its text
          className={`${props.className} field-sizing-content max-h-[70vh] min-h-40`}
          onChange={(e) => onChange(e.target.value)}
        />
      ) : (
        <input {...props} type={type} onChange={(e) => onChange(e.target.value)} />
      )}
      {hint && <p className="text-xs text-text-subtle mt-1">{hint}</p>}
      <FieldError field={field} errors={errors} />
    </div>
  );
}

function Check({
  field, label, checked, onChange, disabled, hint,
}: {
  field: string;
  label?: string;
  checked: boolean;
  onChange: (v: boolean) => void;
  disabled: boolean;
  hint?: string;
}) {
  const t = useTranslations('journalSettings.fields');
  return (
    <label className="flex items-start gap-3 text-sm text-text">
      <input
        type="checkbox"
        className="mt-1"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        data-field={field}
      />
      <span>
        {label ?? t(field)}
        {hint && <span className="block text-xs text-text-subtle">{hint}</span>}
      </span>
    </label>
  );
}

function toggle(list: string[], item: string, on: boolean): string[] {
  return on ? [...list.filter((x) => x !== item), item] : list.filter((x) => x !== item);
}

// ── Page ──────────────────────────────────────────────────────────────────

export default function JournalSettingsPage() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const t = useTranslations('journalSettings');
  const canEdit = canEditJournal(user, id);

  const [saved, setSaved] = useState<JournalSettings | null>(null);
  const [draft, setDraft] = useState<JournalSettings | null>(null);
  const [catalog, setCatalog] = useState<JournalCatalog | null>(null);
  const [loadState, setLoadState] = useState<LoadState>('loading');
  const [loadError, setLoadError] = useState('');

  const [errors, setErrors] = useState<Record<SectionId, Errors>>({ profile: {}, languages: {}, review: {}, ai: {} });
  const [messages, setMessages] = useState<Partial<Record<SectionId, { ok: boolean; text: string }>>>({});
  const [saving, setSaving] = useState<SectionId | 'open' | null>(null);
  const [openErrors, setOpenErrors] = useState<Errors>({});
  const [openMessage, setOpenMessage] = useState('');

  const load = useCallback(async () => {
    try {
      const [settingsRes, catalogRes] = await Promise.all([journalSettingsApi.get(id), journalSettingsApi.catalog()]);
      setSaved(settingsRes.data);
      setDraft(settingsRes.data);
      setCatalog(catalogRes.data);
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

  useEffect(() => { load(); }, [load]);

  const set = <K extends keyof JournalSettings>(field: K, value: JournalSettings[K]) =>
    setDraft((d) => (d ? { ...d, [field]: value } : d));

  const saveSection = async (section: SectionId) => {
    if (!draft) return;
    setSaving(section);
    setMessages((m) => ({ ...m, [section]: undefined }));
    setErrors((e) => ({ ...e, [section]: {} }));
    try {
      const res = await journalSettingsApi.update(id, sectionPayload(section, draft));
      setSaved(res.data);
      // Keep unsaved edits in other sections; take this section from the server.
      setDraft((d) => {
        if (!d) return res.data;
        const next = { ...d };
        for (const f of SECTIONS[section].fields) (next as Record<string, unknown>)[f] = res.data[f];
        return next;
      });
      setMessages((m) => ({ ...m, [section]: { ok: true, text: t('saved') } }));
    } catch (err) {
      const byField = fieldErrors(err);
      setErrors((e) => ({ ...e, [section]: byField }));
      // Errors on fields outside this section (e.g. a required field for an
      // open journal) are named in the message.
      const outside = Object.keys(byField).filter((f) => !(SECTIONS[section].fields as readonly string[]).includes(f));
      const fallback = apiErrorMessage(err, t('saveFailed'), t('forbiddenSave'));
      const label = (f: string) => (t.has(`fields.${f}`) ? t(`fields.${f}`) : f);
      setMessages((m) => ({
        ...m,
        [section]: {
          ok: false,
          text: outside.length
            ? t('outside', {
                message: fallback,
                fields: outside.map((f) => t('outsideField', { field: label(f), error: byField[f] })).join('; '),
              })
            : Object.keys(byField).length ? t('fixBelow') : fallback,
        },
      }));
    } finally {
      setSaving(null);
    }
  };

  const setOpen = async (open: boolean) => {
    setSaving('open');
    setOpenErrors({});
    setOpenMessage('');
    try {
      const res = await journalSettingsApi.update(id, { open_for_submissions: open });
      setSaved(res.data);
      setDraft((d) => (d ? { ...d, open_for_submissions: res.data.open_for_submissions } : d));
    } catch (err) {
      setOpenErrors(fieldErrors(err));
      setOpenMessage(apiErrorMessage(err, t('saveFailed'), t('forbiddenSave')));
    } finally {
      setSaving(null);
    }
  };

  const backLink = (
    <Link href="/dashboard/journal-specs" className="btn-ghost text-sm inline-flex items-center gap-2 px-2 py-2">
      <ArrowLeftIcon className="w-4 h-4" /> {t('back')}
    </Link>
  );

  if (loadState === 'loading') {
    return (
      <div className="page space-y-3">
        {[1, 2, 3].map((i) => (
          <div key={i} className="card p-5"><div className="skeleton h-10 w-full rounded" /></div>
        ))}
      </div>
    );
  }

  if (loadState !== 'ready' || !draft || !saved || !catalog) {
    const message = loadState === 'forbidden' ? t('forbidden') : loadState === 'not-found' ? t('notFound') : loadError;
    return (
      <div className="page">
        {backLink}
        <div className="card p-8 mt-4 text-center">
          <p className="font-medium text-text mb-1">
            {loadState === 'forbidden' ? t('forbiddenTitle') : loadState === 'not-found' ? t('notFoundTitle') : t('errorTitle')}
          </p>
          <p role="alert" className="text-sm text-text-subtle">{message}</p>
        </div>
      </div>
    );
  }

  const ro = !canEdit;
  const assistantNames = Object.fromEntries(catalog.assistants.map((a) => [a.id, a.name]));
  const license = catalog.licenses.find((l) => l.id === draft.default_license);
  const missingToOpen = Object.keys(openErrors);

  const sectionFooter = (section: SectionId) =>
    canEdit && (
      <div className="flex items-center gap-3 pt-2">
        <button
          type="button"
          onClick={() => saveSection(section)}
          disabled={saving !== null}
          className="btn-primary text-sm"
        >
          {saving === section ? t('saving') : t(`saveSection.${section}`)}
        </button>
        {messages[section] && (
          <p role="status" className={`text-sm ${messages[section]?.ok ? 'text-success' : 'text-danger'}`}>
            {messages[section]?.text}
          </p>
        )}
      </div>
    );

  const e = errors;

  return (
    <div className="page">
      {backLink}
      <PageHeader
        className="mt-4 mb-6"
        eyebrow={saved.name}
        title={t('title')}
        description={
          <>
            {canEdit ? t('eachSection') : t('readOnly')}{' '}
            <a href={`/j/${saved.short_name}`} target="_blank" rel="noreferrer" className="link">
              {t('viewPublic')}<span aria-hidden> ↗</span>
              <span className="sr-only"> {t('newTab')}</span>
            </a>
          </>
        }
      />

      {/* Open for submissions */}
      <div className="card p-6 mb-6">
        <Check
          field="open_for_submissions"
          checked={draft.open_for_submissions}
          disabled={ro || saving !== null}
          onChange={setOpen}
          hint={
            draft.open_for_submissions ? t('openHint') : t('closedHint')
          }
        />
        {openMessage && (
          <div role="alert" className="text-sm text-danger mt-3">
            {missingToOpen.length ? (
              <>
                {t('fillFirst')}
                <ul className="list-disc ml-5 mt-1">
                  {missingToOpen.map((f) => <li key={f}>{t.has(`fields.${f}`) ? t(`fields.${f}`) : f}</li>)}
                </ul>
              </>
            ) : (
              openMessage
            )}
          </div>
        )}
      </div>

      {/* Profile */}
      <section className="card p-6 mb-6 space-y-4" aria-labelledby="profile-title">
        <h2 id="profile-title" className="font-semibold text-text">{t('sections.profile')}</h2>
        <TextField field="name" value={draft.name} onChange={(v) => set('name', v)} errors={e.profile} disabled={ro} />
        <TextField
          field="short_name" value={draft.short_name} onChange={(v) => set('short_name', v)} errors={e.profile} disabled={ro}
          hint={t('hints.short_name')}
        />
        <TextField field="description" value={draft.description} onChange={(v) => set('description', v)} errors={e.profile} disabled={ro} multiline hint={t('hints.lists')} />
        <TextField field="scope" value={draft.scope} onChange={(v) => set('scope', v)} errors={e.profile} disabled={ro} multiline hint={t('hints.lists')} />
        <TextField field="publisher" value={draft.publisher} onChange={(v) => set('publisher', v)} errors={e.profile} disabled={ro} />
        <div className="grid sm:grid-cols-2 gap-4">
          <TextField field="issn_print" value={draft.issn_print} onChange={(v) => set('issn_print', v)} errors={e.profile} disabled={ro} hint={t('hints.issn_print')} />
          <TextField field="issn_online" value={draft.issn_online} onChange={(v) => set('issn_online', v)} errors={e.profile} disabled={ro} />
        </div>
        <TextField field="contact_email" type="email" value={draft.contact_email} onChange={(v) => set('contact_email', v)} errors={e.profile} disabled={ro} hint={t('hints.contact_email')} />
        <TextField field="author_guidelines" value={draft.author_guidelines} onChange={(v) => set('author_guidelines', v)} errors={e.profile} disabled={ro} multiline hint={t('hints.lists')} />
        <TextField
          field="review_guidelines" value={draft.review_guidelines} onChange={(v) => set('review_guidelines', v)} errors={e.profile} disabled={ro} multiline
          hint={t('hints.review_guidelines')}
        />
        {sectionFooter('profile')}
      </section>

      {/* Languages and license */}
      <section className="card p-6 mb-6 space-y-4" aria-labelledby="languages-title">
        <h2 id="languages-title" className="font-semibold text-text">{t('sections.languages')}</h2>
        <div>
          <label htmlFor="primary_language" className="block text-sm font-medium text-text mb-1">{t('fields.primary_language')}</label>
          <select
            id="primary_language" className="input-base w-full sm:w-64" disabled={ro}
            value={draft.primary_language ?? ''} onChange={(ev) => set('primary_language', ev.target.value || null)}
          >
            <option value="">{t('notSet')}</option>
            {catalog.languages.map((l) => <option key={l.tag} value={l.tag}>{l.name}</option>)}
          </select>
          <p className="text-xs text-text-subtle mt-1">{t('hints.primary_language')}</p>
          <FieldError field="primary_language" errors={e.languages} />
        </div>
        <fieldset>
          <legend className="block text-sm font-medium text-text mb-2">{t('fields.other_languages')}</legend>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            {catalog.languages.filter((l) => l.tag !== draft.primary_language).map((l) => (
              <Check
                key={l.tag} field={`other_languages.${l.tag}`} label={l.name} disabled={ro}
                checked={draft.other_languages.includes(l.tag)}
                onChange={(on) => set('other_languages', toggle(draft.other_languages, l.tag, on))}
              />
            ))}
          </div>
          <p className="text-xs text-text-subtle mt-1">{t('hints.other_languages')}</p>
          <FieldError field="other_languages" errors={e.languages} />
        </fieldset>
        <div>
          <label htmlFor="default_license" className="block text-sm font-medium text-text mb-1">{t('fields.default_license')}</label>
          <select
            id="default_license" className="input-base w-full sm:w-64" disabled={ro}
            value={draft.default_license ?? ''} onChange={(ev) => set('default_license', ev.target.value || null)}
          >
            <option value="">{t('notSet')}</option>
            {catalog.licenses.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
          </select>
          <p className="text-xs text-text-subtle mt-1">
            {t('hints.default_license')}
            {license && <> <a href={license.url} target="_blank" rel="noreferrer" className="underline">{t('readLicense', { name: license.name })}</a>.</>}
          </p>
          <FieldError field="default_license" errors={e.languages} />
        </div>
        {sectionFooter('languages')}
      </section>

      {/* Review */}
      <section className="card p-6 mb-6 space-y-4" aria-labelledby="review-title">
        <h2 id="review-title" className="font-semibold text-text">{t('sections.review')}</h2>
        <fieldset>
          <legend className="block text-sm font-medium text-text mb-2">{t('fields.blind_mode')}</legend>
          {(['DOUBLE_BLIND', 'SINGLE_BLIND'] as const).map((value) => (
            <label key={value} className="flex items-start gap-3 text-sm text-text mb-2">
              <input
                type="radio" name="blind_mode" className="mt-1" value={value} disabled={ro}
                checked={draft.blind_mode === value} onChange={() => set('blind_mode', value)}
              />
              <span>{t(`blind.${value}.label`)}<span className="block text-xs text-text-subtle">{t(`blind.${value}.hint`)}</span></span>
            </label>
          ))}
          <p className="text-xs text-text-subtle">{t('blindChange')}</p>
          <FieldError field="blind_mode" errors={e.review} />
        </fieldset>
        <div className="grid sm:grid-cols-2 gap-4">
          <TextField
            field="reviewers_per_paper" type="number" value={draft.reviewers_per_paper} errors={e.review} disabled={ro}
            onChange={(v) => set('reviewers_per_paper', Number(v))} hint={t('hints.reviewers_per_paper')}
          />
          <TextField
            field="review_days" type="number" value={draft.review_days} errors={e.review} disabled={ro}
            onChange={(v) => set('review_days', Number(v))} hint={t('hints.review_days')}
          />
        </div>
        <Check
          field="allow_suggested_reviewers" checked={draft.allow_suggested_reviewers} disabled={ro}
          onChange={(v) => set('allow_suggested_reviewers', v)}
          hint={t('hints.allow_suggested_reviewers')}
        />
        <Check
          field="require_coauthor_confirmation" checked={draft.require_coauthor_confirmation} disabled={ro}
          onChange={(v) => set('require_coauthor_confirmation', v)}
          hint={t('hints.require_coauthor_confirmation')}
        />
        {sectionFooter('review')}
      </section>

      {/* AI policy */}
      <section className="card p-6 mb-6 space-y-4" aria-labelledby="ai-title">
        <h2 id="ai-title" className="font-semibold text-text">{t('sections.ai')}</h2>
        <Check
          field="ai_enabled" checked={draft.ai_enabled} disabled={ro} onChange={(v) => set('ai_enabled', v)}
          hint={t('hints.ai_enabled')}
        />
        <fieldset disabled={ro || !draft.ai_enabled} className="space-y-2">
          <legend className="block text-sm font-medium text-text mb-2">{t('fields.allowed_assistants')}</legend>
          {catalog.assistants.map((a) => (
            <Check
              key={a.id} field={`allowed_assistants.${a.id}`} label={a.name} disabled={ro || !draft.ai_enabled}
              checked={draft.allowed_assistants.includes(a.id)}
              onChange={(on) => set('allowed_assistants', toggle(draft.allowed_assistants, a.id, on))}
            />
          ))}
          <FieldError field="allowed_assistants" errors={e.ai} />
        </fieldset>
        <Check
          field="ai_local_only" checked={draft.ai_local_only} disabled={ro || !draft.ai_enabled}
          onChange={(v) => set('ai_local_only', v)}
          hint={t('hints.ai_local_only')}
        />
        <fieldset disabled={ro || !draft.ai_enabled || draft.ai_local_only} className="space-y-2">
          <legend className="block text-sm font-medium text-text mb-2">{t('fields.allowed_providers')}</legend>
          <p className="text-xs text-text-subtle">{t('hints.allowed_providers')}</p>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
            {catalog.providers.map((p) => (
              <Check
                key={p} field={`allowed_providers.${p}`} label={p} disabled={ro || !draft.ai_enabled || draft.ai_local_only}
                checked={draft.allowed_providers.includes(p)}
                onChange={(on) => set('allowed_providers', toggle(draft.allowed_providers, p, on))}
              />
            ))}
          </div>
          <FieldError field="allowed_providers" errors={e.ai} />
        </fieldset>
        <Check
          field="author_disclosure_required" checked={draft.author_disclosure_required} disabled={ro}
          onChange={(v) => set('author_disclosure_required', v)}
          hint={t('hints.author_disclosure_required')}
        />
        <Check
          field="author_consent_required" checked={draft.author_consent_required} disabled={ro || !draft.ai_enabled}
          onChange={(v) => set('author_consent_required', v)}
          hint={t('hints.author_consent_required')}
        />
        <div className="rounded border border-border-subtle bg-surface-sunken p-4">
          <h3 className="text-xs font-bold uppercase tracking-wider text-text-muted mb-2">{t('authorsSee')}</h3>
          <ul className="list-disc ml-5 text-sm text-text space-y-1">
            {aiPolicySummary(draft, assistantNames, (k, v) => t(`policy.${k}`, v)).map((line) => <li key={line}>{line}</li>)}
          </ul>
        </div>
        {sectionFooter('ai')}
      </section>

      {canEdit && <ApcPaymentCard journalId={id} />}
      {canEdit && <PoolConnectionCard journalId={id} />}
    </div>
  );
}
