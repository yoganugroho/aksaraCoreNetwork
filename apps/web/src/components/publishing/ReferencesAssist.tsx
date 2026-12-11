'use client';

/**
 * AI reference structuring (SPEC-publishing AI section; task PB9): drafts a
 * structure for each reference; the editor ticks the ones to keep. Only the
 * ticked ones are saved; nothing is saved before. The server checks the
 * journal's AI policy and drops any DOI not written in the reference.
 */
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import { type ReferenceDraft, draftLine } from '@/lib/publishing';
import { publishingApi } from '@/lib/publishing-api';

export default function ReferencesAssist({ articleId, references, onDone }: {
  articleId: string;
  references: string[];
  onDone: () => void;
}) {
  const t = useTranslations('publishing.refs');
  const [run, setRun] = useState<{ id: string; drafts: ReferenceDraft[] } | null>(null);
  const [keep, setKeep] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const draft = async () => {
    setBusy(true);
    setError(null);
    try {
      const { data } = await publishingApi.structureReferences(articleId);
      setRun({ id: data.run_id, drafts: data.drafts });
      setKeep(new Set(data.drafts.map((d) => d.position)));
    } catch (err) {
      setError(apiErrorMessage(err, t('failed'), t('notAllowed')));
    } finally {
      setBusy(false);
    }
  };

  const save = async () => {
    if (!run) return;
    setBusy(true);
    setError(null);
    try {
      await publishingApi.decideReferences(articleId, run.id, run.drafts.filter((d) => keep.has(d.position)));
      setRun(null);
      onDone();
    } catch (err) {
      setError(apiErrorMessage(err, t('saveFailed')));
    } finally {
      setBusy(false);
    }
  };

  const toggle = (position: number) =>
    setKeep((k) => {
      const next = new Set(k);
      if (next.has(position)) next.delete(position);
      else next.add(position);
      return next;
    });

  if (references.length === 0) return null;
  return (
    <section aria-labelledby="refs-ai-heading" className="card space-y-3 p-5">
      <h2 id="refs-ai-heading" className="font-display text-lg">{t('title')}</h2>
      <p className="text-sm text-text-muted">{t('intro')}</p>
      {!run && (
        <button type="button" className="btn-secondary" disabled={busy} onClick={draft}>
          {busy ? t('structuring') : t('structure')}
        </button>
      )}
      {run && (
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); save(); }}>
          <ol className="space-y-3">
            {run.drafts.map((d) => (
              <li key={d.position} className="space-y-1 text-sm">
                <p className="text-text-muted">{d.position}. {references[d.position - 1]}</p>
                <label className="flex items-start gap-2">
                  <input type="checkbox" checked={keep.has(d.position)} onChange={() => toggle(d.position)} />
                  <span>{draftLine(d) || t('nothing')}</span>
                </label>
              </li>
            ))}
          </ol>
          <div className="flex flex-wrap gap-2">
            <button type="submit" className="btn-primary" disabled={busy}>
              {busy ? t('saving') : t('keep', { kept: keep.size, total: run.drafts.length })}
            </button>
            <button type="button" className="btn-secondary" disabled={busy} onClick={() => { setKeep(new Set()); }}>
              {t('untick')}
            </button>
          </div>
        </form>
      )}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </section>
  );
}
