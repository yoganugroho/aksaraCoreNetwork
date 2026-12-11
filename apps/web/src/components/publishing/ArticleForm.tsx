'use client';

/**
 * The article's metadata (SPEC-publishing R2, R3; task PB6): texts per
 * language, contributors with their affiliations, references one per line,
 * license, type, and pages or an article number. Used to edit an article and
 * to enter one by hand; the caller decides what saving does.
 */
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import { type ArticleFields, type ContributorInput, type TextRow, pagesConflict } from '@/lib/publishing';

const emptyContributor = (): ContributorInput => ({
  given_name: null,
  family_name: null,
  display_name: '',
  orcid_ref: null,
  credit_roles: [],
  is_corresponding: false,
  affiliations: [],
});

interface Props {
  initial: ArticleFields;
  primaryLanguage: string;
  submitLabel: string;
  busyLabel: string;
  failure: string;
  /** Extra fields shown above the button (a file input, a DOI). */
  children?: React.ReactNode;
  onSubmit: (fields: ArticleFields) => Promise<unknown>;
}

export default function ArticleForm({ initial, primaryLanguage, submitLabel, busyLabel, failure, children, onSubmit }: Props) {
  const t = useTranslations('publishing.form');
  const [texts, setTexts] = useState<TextRow[]>(
    initial.texts.length ? initial.texts : [{ language: primaryLanguage, title: '', abstract: '', keywords: [] }],
  );
  const [people, setPeople] = useState<ContributorInput[]>(initial.contributors);
  const [references, setReferences] = useState(initial.references.join('\n'));
  const [license, setLicense] = useState(initial.license_url ?? '');
  const [type, setType] = useState(initial.article_type ?? '');
  const [firstPage, setFirstPage] = useState(initial.first_page ?? '');
  const [lastPage, setLastPage] = useState(initial.last_page ?? '');
  const [number, setNumber] = useState(initial.article_number ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const pages = pagesConflict({ first_page: firstPage, last_page: lastPage, article_number: number });
  const text = (i: number, patch: Partial<TextRow>) => setTexts(texts.map((row, n) => (n === i ? { ...row, ...patch } : row)));
  const person = (i: number, patch: Partial<ContributorInput>) =>
    setPeople(people.map((p, n) => (n === i ? { ...p, ...patch } : p)));
  const blank = (v: string) => (v.trim() ? v.trim() : null);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await onSubmit({
        texts: texts.map((row) => ({ ...row, title: blank(row.title ?? ''), abstract: blank(row.abstract ?? '') })),
        contributors: people.map((p) => ({
          ...p,
          orcid_ref: blank(p.orcid_ref ?? ''),
          affiliations: p.affiliations.filter((a) => a.name.trim()),
        })),
        references: references.split('\n').map((r) => r.trim()).filter(Boolean),
        license_url: blank(license),
        article_type: blank(type),
        first_page: blank(firstPage),
        last_page: blank(lastPage),
        article_number: blank(number),
      });
    } catch (err) {
      setError(apiErrorMessage(err, failure));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="space-y-8" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <fieldset className="space-y-4">
        <legend className="font-display text-lg">{t('texts')}</legend>
        {texts.map((row, i) => (
          <div key={i} className="card space-y-3 p-5">
            <div className="flex flex-wrap items-end gap-3">
              <div>
                <label htmlFor={`lang-${i}`} className="label-base">{t('language')}</label>
                <input id={`lang-${i}`} className="input-base w-28" value={row.language} required
                  onChange={(e) => text(i, { language: e.target.value })} />
              </div>
              {texts.length > 1 && (
                <button type="button" className="btn-secondary" onClick={() => setTexts(texts.filter((_, n) => n !== i))}>
                  {t('removeLanguage')}
                </button>
              )}
            </div>
            <div>
              <label htmlFor={`title-${i}`} className="label-base">{t('title')}</label>
              <input id={`title-${i}`} className="input-base w-full" value={row.title ?? ''}
                onChange={(e) => text(i, { title: e.target.value })} />
            </div>
            <div>
              <label htmlFor={`abstract-${i}`} className="label-base">{t('abstract')}</label>
              <textarea id={`abstract-${i}`} className="input-base w-full font-sans" rows={5} value={row.abstract ?? ''}
                onChange={(e) => text(i, { abstract: e.target.value })} />
            </div>
            <div>
              <label htmlFor={`keywords-${i}`} className="label-base">{t('keywords')}</label>
              <input id={`keywords-${i}`} className="input-base w-full" value={row.keywords.join(', ')}
                onChange={(e) => text(i, { keywords: e.target.value.split(',').map((k) => k.trim()).filter(Boolean) })} />
            </div>
          </div>
        ))}
        <button type="button" className="btn-secondary"
          onClick={() => setTexts([...texts, { language: '', title: '', abstract: '', keywords: [] }])}>
          {t('addLanguage')}
        </button>
      </fieldset>

      <fieldset className="space-y-4">
        <legend className="font-display text-lg">{t('contributors')}</legend>
        {people.map((p, i) => (
          <div key={i} className="card space-y-3 p-5">
            <div className="grid gap-3 md:grid-cols-3">
              <div>
                <label htmlFor={`display-${i}`} className="label-base">{t('displayName')}</label>
                <input id={`display-${i}`} className="input-base w-full" value={p.display_name} required
                  onChange={(e) => person(i, { display_name: e.target.value })} />
              </div>
              <div>
                <label htmlFor={`given-${i}`} className="label-base">{t('givenName')}</label>
                <input id={`given-${i}`} className="input-base w-full" value={p.given_name ?? ''}
                  onChange={(e) => person(i, { given_name: e.target.value || null })} />
              </div>
              <div>
                <label htmlFor={`family-${i}`} className="label-base">{t('familyName')}</label>
                <input id={`family-${i}`} className="input-base w-full" value={p.family_name ?? ''}
                  onChange={(e) => person(i, { family_name: e.target.value || null })} />
              </div>
            </div>
            <div className="flex flex-wrap items-end gap-4">
              <div>
                <label htmlFor={`orcid-${i}`} className="label-base">{t('orcid')}</label>
                <input id={`orcid-${i}`} className="input-base w-56 font-mono" placeholder="0000-0000-0000-0000"
                  value={p.orcid_ref ?? ''} onChange={(e) => person(i, { orcid_ref: e.target.value })} />
              </div>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={p.is_corresponding}
                  onChange={(e) => person(i, { is_corresponding: e.target.checked })} />
                {t('corresponding')}
              </label>
              <button type="button" className="btn-secondary" onClick={() => setPeople(people.filter((_, n) => n !== i))}>
                {t('remove')}
              </button>
            </div>
            <div>
              <label htmlFor={`aff-${i}`} className="label-base">{t('affiliations')}</label>
              <textarea id={`aff-${i}`} className="input-base w-full font-sans" rows={2}
                value={p.affiliations.map((a) => a.name).join('\n')}
                onChange={(e) => person(i, {
                  affiliations: e.target.value.split('\n').map((name, n) => ({
                    name,
                    ror_id: p.affiliations[n]?.name === name ? p.affiliations[n].ror_id : null,
                  })),
                })} />
            </div>
          </div>
        ))}
        <button type="button" className="btn-secondary" onClick={() => setPeople([...people, emptyContributor()])}>
          {t('addContributor')}
        </button>
      </fieldset>

      <fieldset className="space-y-4">
        <legend className="font-display text-lg">{t('details')}</legend>
        <div className="grid gap-4 md:grid-cols-2">
          <div>
            <label htmlFor="license" className="label-base">{t('license')}</label>
            <input id="license" type="url" className="input-base w-full" value={license}
              onChange={(e) => setLicense(e.target.value)} />
          </div>
          <div>
            <label htmlFor="type" className="label-base">{t('type')}</label>
            <input id="type" className="input-base w-full" placeholder={t('typePlaceholder')} value={type}
              onChange={(e) => setType(e.target.value)} />
          </div>
        </div>
        <div className="flex flex-wrap items-end gap-4">
          <div>
            <label htmlFor="first-page" className="label-base">{t('firstPage')}</label>
            <input id="first-page" className="input-base w-24" value={firstPage} onChange={(e) => setFirstPage(e.target.value)} />
          </div>
          <div>
            <label htmlFor="last-page" className="label-base">{t('lastPage')}</label>
            <input id="last-page" className="input-base w-24" value={lastPage} onChange={(e) => setLastPage(e.target.value)} />
          </div>
          <span className="pb-2 text-sm text-text-muted">{t('or')}</span>
          <div>
            <label htmlFor="article-number" className="label-base">{t('articleNumber')}</label>
            <input id="article-number" className="input-base w-32" placeholder="e123" value={number}
              onChange={(e) => setNumber(e.target.value)} />
          </div>
        </div>
        {pages && <p role="alert" className="text-sm text-danger">{t('pagesOrNumber')}</p>}
        <div>
          <label htmlFor="references" className="label-base">{t('references')}</label>
          <textarea id="references" className="input-base w-full font-sans" rows={8} value={references}
            onChange={(e) => setReferences(e.target.value)} />
        </div>
      </fieldset>

      {children}

      <div className="space-y-2">
        <button type="submit" className="btn-primary" disabled={busy || pages}>
          {busy ? busyLabel : submitLabel}
        </button>
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      </div>
    </form>
  );
}
