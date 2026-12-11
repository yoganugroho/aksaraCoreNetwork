'use client';

/** Details (R3): title, abstract and keywords per journal language; references; cover letter. */
import { useState } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import { fieldErrors } from '@/lib/journal-settings';
import { languageName } from '@/components/journal-site/format';
import TranslationBar from '@/components/publishing/TranslationBar';
import { submissionsApi } from '@/lib/submissions-api';
import SuggestionsPanel from './SuggestionsPanel';
import type { StepProps } from './SubmissionWizard';

export default function DetailsStep({ draft, reload, locked }: StepProps) {
  const { journal } = draft;
  const t = useTranslations('submissions.details');
  const locale = useLocale();
  const primary = journal.primary_language ?? 'und';
  const languages = [primary, ...journal.other_languages];
  const [language, setLanguage] = useState(primary);
  const saved = draft.texts.find((x) => x.language === language);
  const [title, setTitle] = useState(saved?.title ?? '');
  const [abstract, setAbstract] = useState(saved?.abstract ?? '');
  const [keywords, setKeywords] = useState((saved?.keywords ?? []).join(', '));
  const [references, setReferences] = useState(draft.reference_list.join('\n'));
  const [coverLetter, setCoverLetter] = useState(draft.cover_letter ?? '');
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const pick = (tag: string) => {
    const text = draft.texts.find((x) => x.language === tag);
    setLanguage(tag);
    setTitle(text?.title ?? '');
    setAbstract(text?.abstract ?? '');
    setKeywords((text?.keywords ?? []).join(', '));
    setErrors({});
  };

  const save = async () => {
    setSaving(true);
    setErrors({});
    setMessage(null);
    try {
      await submissionsApi.putText(draft.id, language, {
        title: title.trim() || null,
        abstract: abstract.trim() || null,
        keywords: keywords.split(',').map((k) => k.trim()).filter(Boolean),
      });
      await submissionsApi.putReferences(draft.id, references.split('\n').map((r) => r.trim()).filter(Boolean));
      await submissionsApi.putCoverLetter(draft.id, coverLetter.trim() || null);
      await reload();
      setMessage(t('saved'));
    } catch (err) {
      const found = fieldErrors(err);
      setErrors(found);
      if (!Object.keys(found).length) setMessage(apiErrorMessage(err, t('saveFailed')));
    } finally {
      setSaving(false);
    }
  };

  const err = (field: string) =>
    errors[field] ? <p role="alert" className="text-xs text-danger mt-1">{errors[field]}</p> : null;

  return (
    <div className="space-y-6">
      {journal.extraction_allowed && !locked && <SuggestionsPanel draft={draft} reload={reload} />}

      {languages.length > 1 && (
        <div role="tablist" aria-label={t('languages')} className="flex gap-2">
          {languages.map((tag) => (
            <button
              key={tag}
              type="button"
              role="tab"
              aria-selected={tag === language}
              className={tag === language ? 'btn-secondary text-sm' : 'btn-ghost text-sm'}
              onClick={() => pick(tag)}
            >
              {tag === primary ? t('required', { language: languageName(tag, locale) }) : languageName(tag, locale)}
            </button>
          ))}
        </div>
      )}

      {language !== primary && (
        <TranslationBar
          languageName={languageName(language, locale)}
          text={saved}
          canTranslate={journal.translation_allowed && !locked}
          onTranslate={async () => {
            const { data } = await submissionsApi.translate(draft.id, language);
            setTitle(data.title ?? '');
            setAbstract(data.abstract ?? '');
            setKeywords((data.keywords ?? []).join(', '));
          }}
          onApprove={() => submissionsApi.approveText(draft.id, language)}
          onDone={() => { void reload(); }}
        />
      )}

      <div>
        <label htmlFor="title" className="label-base">{t('title')}{language === primary && <span className="text-danger"> *</span>}</label>
        <input id="title" className="input-base w-full" value={title} maxLength={500} disabled={locked}
          onChange={(e) => setTitle(e.target.value)} aria-invalid={Boolean(errors.title)} />
        {err('title')}
      </div>
      <div>
        <label htmlFor="abstract" className="label-base">{t('abstract')}{language === primary && <span className="text-danger"> *</span>}</label>
        <textarea id="abstract" rows={8} className="input-base w-full" value={abstract} maxLength={5000} disabled={locked}
          onChange={(e) => setAbstract(e.target.value)} aria-invalid={Boolean(errors.abstract)} />
        {err('abstract')}
      </div>
      <div>
        <label htmlFor="keywords" className="label-base">{t('keywords')}</label>
        <p className="text-xs text-text-muted">{t('keywordsHint')}</p>
        <input id="keywords" className="input-base w-full" value={keywords} disabled={locked}
          onChange={(e) => setKeywords(e.target.value)} aria-invalid={Boolean(errors.keywords)} />
        {err('keywords')}
      </div>
      <div>
        <label htmlFor="references" className="label-base">{t('references')}</label>
        <p className="text-xs text-text-muted">{t('referencesHint')}</p>
        <textarea id="references" rows={6} className="input-base w-full font-mono text-xs" value={references}
          disabled={locked} onChange={(e) => setReferences(e.target.value)} />
        {Object.entries(errors).filter(([f]) => f.startsWith('references')).map(([f, m]) => (
          <p key={f} role="alert" className="text-xs text-danger mt-1">{m}</p>
        ))}
      </div>
      <div>
        <label htmlFor="cover-letter" className="label-base">{t('coverLetter')}</label>
        <p className="text-xs text-text-muted">{t('coverLetterHint')}</p>
        <textarea id="cover-letter" rows={5} className="input-base w-full" value={coverLetter} disabled={locked}
          onChange={(e) => setCoverLetter(e.target.value)} />
      </div>

      {!locked && (
        <div className="flex items-center gap-3">
          <button type="button" className="btn-primary" onClick={save} disabled={saving}>
            {saving ? t('saving') : t('save')}
          </button>
          {message && <p role="status" className="text-sm text-text-muted">{message}</p>}
        </div>
      )}
    </div>
  );
}
