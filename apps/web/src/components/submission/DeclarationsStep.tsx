'use client';

/** Declarations (R6): AI use, conflicts of interest, funding, ethics. The license is agreed at submit. */
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import { fieldErrors } from '@/lib/journal-settings';
import type { Declarations } from '@/lib/submissions';
import { submissionsApi } from '@/lib/submissions-api';
import type { StepProps } from './SubmissionWizard';

export default function DeclarationsStep({ draft, reload, locked }: StepProps) {
  const t = useTranslations('submissions.declarations');
  const tc = useTranslations('common');
  const saved = draft.declarations;
  const [aiUsed, setAiUsed] = useState<boolean | null>(saved.ai_use ? saved.ai_use.used : null);
  const [aiText, setAiText] = useState(saved.ai_use?.description ?? '');
  const [noConflicts, setNoConflicts] = useState<boolean | null>(saved.conflicts ? saved.conflicts.none : null);
  const [conflictsText, setConflictsText] = useState(saved.conflicts?.text ?? '');
  const [funding, setFunding] = useState(saved.funding ?? []);
  const [ethics, setEthics] = useState(saved.ethics ?? '');
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const save = async () => {
    const body: Declarations = {};
    if (aiUsed !== null) body.ai_use = aiUsed ? { used: true, description: aiText } : { used: false };
    if (noConflicts !== null) body.conflicts = noConflicts ? { none: true } : { none: false, text: conflictsText };
    const funders = funding.filter((f) => f.funder.trim());
    if (funders.length) body.funding = funders;
    if (ethics.trim()) body.ethics = ethics;
    setSaving(true);
    setErrors({});
    setMessage(null);
    try {
      await submissionsApi.putDeclarations(draft.id, body);
      await reload();
      setMessage(tc('saved'));
    } catch (err) {
      const found = fieldErrors(err);
      setErrors(found);
      if (!Object.keys(found).length) setMessage(apiErrorMessage(err, tc('saveFailed')));
    } finally {
      setSaving(false);
    }
  };

  const err = (key: string) =>
    errors[key] ? <p role="alert" className="text-xs text-danger mt-1">{errors[key]}</p> : null;
  const required = <span className="text-danger"> *</span>;

  return (
    <div className="space-y-6">
      <fieldset>
        <legend className="label-base">{t('aiQuestion')}{draft.journal.author_disclosure_required && required}</legend>
        <div className="flex gap-4 text-sm mt-1">
          <label className="flex items-center gap-2"><input type="radio" name="ai" disabled={locked} checked={aiUsed === false} onChange={() => setAiUsed(false)} /> {tc('no')}</label>
          <label className="flex items-center gap-2"><input type="radio" name="ai" disabled={locked} checked={aiUsed === true} onChange={() => setAiUsed(true)} /> {tc('yes')}</label>
        </div>
        {aiUsed && (
          <textarea aria-label={t('aiHow')} className="input-base w-full mt-2" rows={3} disabled={locked}
            placeholder={t('aiPlaceholder')} value={aiText}
            onChange={(e) => setAiText(e.target.value)} />
        )}
        {err('declarations.ai_use')}
      </fieldset>

      <fieldset>
        <legend className="label-base">{t('conflicts')}{required}</legend>
        <div className="flex gap-4 text-sm mt-1">
          <label className="flex items-center gap-2"><input type="radio" name="coi" disabled={locked} checked={noConflicts === true} onChange={() => setNoConflicts(true)} /> {t('none')}</label>
          <label className="flex items-center gap-2"><input type="radio" name="coi" disabled={locked} checked={noConflicts === false} onChange={() => setNoConflicts(false)} /> {t('declare')}</label>
        </div>
        {noConflicts === false && (
          <textarea aria-label={t('conflicts')} className="input-base w-full mt-2" rows={3} disabled={locked}
            value={conflictsText} onChange={(e) => setConflictsText(e.target.value)} />
        )}
        {err('declarations.conflicts')}
      </fieldset>

      <fieldset>
        <legend className="label-base">{t('funding')}</legend>
        {funding.map((f, i) => (
          <div key={i} className="grid gap-2 sm:grid-cols-[1fr_12rem_auto] mt-2">
            <input aria-label={t('funderLabel', { number: i + 1 })} className="input-base" placeholder={t('funder')} value={f.funder} disabled={locked}
              onChange={(e) => setFunding(funding.map((x, k) => (k === i ? { ...x, funder: e.target.value } : x)))} />
            <input aria-label={t('grantLabel', { number: i + 1 })} className="input-base" placeholder={t('grant')} value={f.grant} disabled={locked}
              onChange={(e) => setFunding(funding.map((x, k) => (k === i ? { ...x, grant: e.target.value } : x)))} />
            {!locked && <button type="button" className="btn-ghost text-sm" onClick={() => setFunding(funding.filter((_, k) => k !== i))}>{tc('remove')}</button>}
          </div>
        ))}
        {!locked && (
          <button type="button" className="btn-ghost text-sm mt-2" onClick={() => setFunding([...funding, { funder: '', grant: '' }])}>
            {t('addFunder')}
          </button>
        )}
        {err('declarations.funding')}
      </fieldset>

      <div>
        <label htmlFor="ethics" className="label-base">{t('ethics')}</label>
        <p className="text-xs text-text-muted">{t('ethicsHint')}</p>
        <textarea id="ethics" className="input-base w-full" rows={3} value={ethics} disabled={locked}
          onChange={(e) => setEthics(e.target.value)} />
        {err('declarations.ethics')}
      </div>

      {!locked && (
        <div className="flex items-center gap-3">
          <button type="button" className="btn-primary" onClick={save} disabled={saving}>
            {saving ? tc('saving') : t('save')}
          </button>
          {message && <p role="status" className="text-sm text-text-muted">{message}</p>}
        </div>
      )}
    </div>
  );
}
