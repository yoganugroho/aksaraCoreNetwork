'use client';

/**
 * A handling editor's recommendation (SPEC-decisions R1): for a decision
 * only the editor-in-chief may send. The EIC is told and sees the note.
 * A recommendation is final once made.
 */
import { useState } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import type { DecisionType, TypeInfo } from '@/lib/decisions';
import { decisionsApi } from '@/lib/decisions-api';

interface Props {
  manuscriptId: string;
  types: TypeInfo[];
  onDone: () => void;
}

export default function RecommendForm({ manuscriptId, types, onDone }: Props) {
  const t = useTranslations('decisions');
  const locale = useLocale();
  const [type, setType] = useState<DecisionType>(types[0].id);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await decisionsApi.recommend(manuscriptId, type, note.trim());
      setNote('');
      onDone();
    } catch (err) {
      setError(apiErrorMessage(err, t('recommend.failed')));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="recommend-heading" className="card space-y-3 p-5">
      <h2 id="recommend-heading" className="font-display text-lg">{t('recommend.title')}</h2>
      <p className="text-sm text-text-muted">
        {t('recommend.intro', {
          types: new Intl.ListFormat(locale, { type: 'disjunction' }).format(types.map((x) => t(`typesInSentence.${x.id}`))),
        })}
      </p>
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <fieldset>
          <legend className="label-base">{t('recommend.label')}</legend>
          <div className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
            {types.map((x) => (
              <label key={x.id} className="flex items-center gap-2">
                <input type="radio" name="recommend-type" checked={type === x.id} onChange={() => setType(x.id)} />
                {t(`types.${x.id}`)}
              </label>
            ))}
          </div>
        </fieldset>
        <div>
          <label htmlFor="recommend-note" className="label-base">{t('recommend.note')}</label>
          <textarea id="recommend-note" className="input-base w-full font-sans" rows={4} value={note}
            onChange={(e) => setNote(e.target.value)} required />
        </div>
        <button type="submit" className="btn-primary" disabled={busy || !note.trim()}>
          {busy ? t('recommend.recording') : t('recommend.submit')}
        </button>
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      </form>
    </section>
  );
}
