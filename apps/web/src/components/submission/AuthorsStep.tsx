'use client';

/** Authors (R4): every author as a row, in order, with ORCID, affiliations (ROR) and CRediT roles. */
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import { fieldErrors } from '@/lib/journal-settings';
import {
  type Affiliation,
  type ContributorInput,
  CREDIT_ROLES,
  moveItem,
  orcidFormatOk,
  rorFormatOk,
  toInput,
} from '@/lib/submissions';
import { submissionsApi } from '@/lib/submissions-api';
import AffiliationInput from './AffiliationInput';
import type { StepProps } from './SubmissionWizard';

const EMPTY: ContributorInput = {
  given_name: null,
  family_name: null,
  display_name: '',
  email: null,
  orcid_ref: null,
  credit_roles: [],
  is_corresponding: false,
  affiliations: [],
};

export default function AuthorsStep({ draft, reload, locked }: StepProps) {
  const t = useTranslations('submissions');
  const [rows, setRows] = useState<ContributorInput[]>(draft.contributors.map(toInput));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const saved = draft.contributors;

  const update = (i: number, patch: Partial<ContributorInput>) =>
    setRows(rows.map((r, k) => (k === i ? { ...r, ...patch } : r)));
  const setCorresponding = (i: number) =>
    setRows(rows.map((r, k) => ({ ...r, is_corresponding: k === i })));
  const updateAffiliation = (i: number, j: number, patch: Partial<Affiliation>) =>
    update(i, { affiliations: rows[i].affiliations.map((a, k) => (k === j ? { ...a, ...patch } : a)) });

  const save = async () => {
    setSaving(true);
    setErrors({});
    setMessage(null);
    try {
      await submissionsApi.putContributors(
        draft.id,
        rows.map((r) => ({
          ...r,
          display_name: r.display_name.trim() || [r.given_name, r.family_name].filter(Boolean).join(' '),
          email: r.email?.trim() || null,
          orcid_ref: r.orcid_ref?.trim() || null,
          affiliations: r.affiliations
            .filter((a) => a.name.trim())
            .map((a) => ({ name: a.name.trim(), ror_id: a.ror_id?.trim() || null })),
        })),
      );
      await reload();
      setMessage(t('authors.saved'));
    } catch (err) {
      const found = fieldErrors(err);
      setErrors(found);
      setMessage(Object.keys(found).length ? t('authors.needFixing') : apiErrorMessage(err, t('authors.saveFailed')));
    } finally {
      setSaving(false);
    }
  };

  const err = (key: string) =>
    errors[key] ? <p role="alert" className="text-xs text-danger mt-1">{errors[key]}</p> : null;

  return (
    <div className="space-y-6">
      <p className="text-sm text-text-muted">
        {t('authors.intro')}
        {draft.journal.require_coauthor_confirmation && t('authors.confirmByEmail')}
      </p>
      {err('contributors')}

      <ol className="space-y-4">
        {rows.map((r, i) => {
          const savedRow = saved.find((c) => c.position === i + 1);
          const orcidWarning = r.orcid_ref && !orcidFormatOk(r.orcid_ref);
          return (
            <li key={i} className="rounded border border-border p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="font-medium">
                  {t('authors.author', { number: i + 1 })}
                  {savedRow?.linked && <span className="badge badge-info ml-2">{t('authors.hasAccount')}</span>}
                  {savedRow?.orcid_verified && <span className="badge badge-success ml-2">{t('authors.orcidVerified')}</span>}
                  {savedRow?.confirmation && (
                    <span className="badge badge-neutral ml-2">{t(`authors.confirmation.${savedRow.confirmation}`)}</span>
                  )}
                </p>
                {!locked && (
                  <div className="flex gap-1">
                    <button type="button" className="btn-ghost text-sm" disabled={i === 0}
                      onClick={() => setRows(moveItem(rows, i, i - 1))}>{t.rich('authors.up', { number: i + 1, hidden: (chunks) => <span className="sr-only">{chunks}</span> })}</button>
                    <button type="button" className="btn-ghost text-sm" disabled={i === rows.length - 1}
                      onClick={() => setRows(moveItem(rows, i, i + 1))}>{t.rich('authors.down', { number: i + 1, hidden: (chunks) => <span className="sr-only">{chunks}</span> })}</button>
                    <button type="button" className="btn-ghost text-sm"
                      onClick={() => setRows(rows.filter((_, k) => k !== i))}>{t.rich('authors.remove', { number: i + 1, hidden: (chunks) => <span className="sr-only">{chunks}</span> })}</button>
                  </div>
                )}
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor={`given-${i}`} className="label-base">{t('authors.givenName')}</label>
                  <input id={`given-${i}`} className="input-base w-full" value={r.given_name ?? ''} disabled={locked}
                    onChange={(e) => update(i, { given_name: e.target.value || null })} />
                </div>
                <div>
                  <label htmlFor={`family-${i}`} className="label-base">{t('authors.familyName')}</label>
                  <input id={`family-${i}`} className="input-base w-full" value={r.family_name ?? ''} disabled={locked}
                    onChange={(e) => update(i, { family_name: e.target.value || null })} />
                </div>
                <div>
                  <label htmlFor={`display-${i}`} className="label-base">{t('authors.displayName')}<span className="text-danger"> *</span></label>
                  <input id={`display-${i}`} className="input-base w-full" value={r.display_name} disabled={locked}
                    onChange={(e) => update(i, { display_name: e.target.value })} />
                  {err(`contributors.${i}.display_name`)}
                </div>
                <div>
                  <label htmlFor={`email-${i}`} className="label-base">{t('authors.email')}</label>
                  <input id={`email-${i}`} type="email" className="input-base w-full" value={r.email ?? ''} disabled={locked}
                    onChange={(e) => update(i, { email: e.target.value || null })} />
                  {err(`contributors.${i}.email`)}
                </div>
                <div>
                  <label htmlFor={`orcid-${i}`} className="label-base">{t('authors.orcid')}</label>
                  <input id={`orcid-${i}`} className="input-base w-full" placeholder="0000-0002-1825-0097" value={r.orcid_ref ?? ''}
                    disabled={locked} onChange={(e) => update(i, { orcid_ref: e.target.value || null })}
                    aria-invalid={Boolean(orcidWarning || errors[`contributors.${i}.orcid_id`])} />
                  {orcidWarning && <p className="text-xs text-warning mt-1">{t('authors.orcidWarning')}</p>}
                  {err(`contributors.${i}.orcid_id`)}
                </div>
                <div className="flex items-end">
                  <label className="flex items-center gap-2 text-sm">
                    <input type="radio" name="corresponding" checked={r.is_corresponding} disabled={locked}
                      onChange={() => setCorresponding(i)} />
                    {t('authors.corresponding')}
                  </label>
                </div>
              </div>

              <div>
                <p className="label-base">{t('authors.affiliations')}</p>
                <p className="text-xs text-text-muted">{t('authors.affiliationsHint')}</p>
                {r.affiliations.map((a, j) => (
                  <div key={j} className="grid gap-2 sm:grid-cols-[1fr_10rem_auto] mt-2">
                    <AffiliationInput label={t('authors.affiliationLabel', { author: i + 1, number: j + 1 })} value={a.name} disabled={locked}
                      onChange={(name) => updateAffiliation(i, j, { name })}
                      onPick={(org) => updateAffiliation(i, j, { name: org.name, ror_id: org.id })} />
                    <input aria-label={t('authors.rorLabel', { author: i + 1, number: j + 1 })} className="input-base" value={a.ror_id ?? ''}
                      placeholder={t('authors.rorPlaceholder')} disabled={locked}
                      aria-invalid={Boolean(a.ror_id && !rorFormatOk(a.ror_id))}
                      onChange={(e) => updateAffiliation(i, j, { ror_id: e.target.value || null })} />
                    {!locked && (
                      <button type="button" className="btn-ghost text-sm"
                        onClick={() => update(i, { affiliations: r.affiliations.filter((_, k) => k !== j) })}>{t('authors.removeAffiliation')}</button>
                    )}
                    {err(`contributors.${i}.affiliations.${j}.ror_id`)}
                  </div>
                ))}
                {!locked && (
                  <button type="button" className="btn-ghost text-sm mt-2"
                    onClick={() => update(i, { affiliations: [...r.affiliations, { name: '', ror_id: null }] })}>
                    {t('authors.addAffiliation')}
                  </button>
                )}
              </div>

              <fieldset>
                <legend className="label-base">{t('authors.credit')}</legend>
                <div className="grid gap-1 sm:grid-cols-2 text-sm mt-1">
                  {CREDIT_ROLES.map((role) => (
                    <label key={role.id} className="flex items-center gap-2">
                      <input type="checkbox" disabled={locked} checked={r.credit_roles.includes(role.id)}
                        onChange={(e) => update(i, {
                          credit_roles: e.target.checked
                            ? [...r.credit_roles, role.id]
                            : r.credit_roles.filter((x) => x !== role.id),
                        })} />
                      {t(`credit.${role.id}`)}
                    </label>
                  ))}
                </div>
              </fieldset>
            </li>
          );
        })}
      </ol>

      {!locked && (
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" className="btn-secondary" onClick={() => setRows([...rows, { ...EMPTY }])}>
            {t('authors.addAuthor')}
          </button>
          <button type="button" className="btn-primary" onClick={save} disabled={saving}>
            {saving ? t('authors.saving') : t('authors.save')}
          </button>
          {message && <p role="status" className="text-sm text-text-muted">{message}</p>}
        </div>
      )}
    </div>
  );
}
