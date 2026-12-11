'use client';

/**
 * The review assistant (SPEC-peer-review AI): drafts, not decisions. It reads
 * the review copy and suggests comments; the reviewer keeps, edits or
 * discards each one. Keeping or editing copies the text into the reviewer's
 * own comments to the author. Nothing enters the review on its own, and
 * the editor sees that the assistant was used once any comment is kept.
 * Shown only when the journal allows the assistant.
 */
import { useCallback, useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import { type AssistantComment, type AssistantView, assistantBusy, pendingFirst } from '@/lib/reviewer';
import { reviewerApi } from '@/lib/reviewer-api';

const POLL_MS = 4000;

interface Props {
  assignmentId: string;
  locked: boolean;
  onCopy: (text: string) => void;
}

export default function AssistantPanel({ assignmentId, locked, onCopy }: Props) {
  const t = useTranslations('reviews.assistant');
  const [view, setView] = useState<AssistantView | null>(null);
  const [editing, setEditing] = useState<{ id: string; text: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    reviewerApi.assistant(assignmentId)
      .then((r) => setView(r.data))
      .catch((err) => setError(apiErrorMessage(err, t('loadFailed'))));
  }, [assignmentId, t]);

  useEffect(load, [load]);

  useEffect(() => {
    if (!assistantBusy(view)) return;
    const timer = setInterval(load, POLL_MS);
    return () => clearInterval(timer);
  }, [view, load]);

  const start = async () => {
    setBusy('start');
    setError(null);
    try {
      setView((await reviewerApi.startAssistant(assignmentId)).data);
    } catch (err) {
      setError(apiErrorMessage(err, t('startFailed'), t('notAllowed')));
    } finally {
      setBusy(null);
    }
  };

  const choose = async (c: AssistantComment, action: 'keep' | 'edit' | 'discard', text?: string) => {
    setBusy(c.id);
    setError(null);
    try {
      const { data } = await reviewerApi.choose(assignmentId, c.id, action, text);
      setView((v) => v && { ...v, comments: v.comments.map((x) => (x.id === c.id ? data : x)) });
      if (action !== 'discard') onCopy(action === 'edit' ? (text ?? '') : c.content);
      setEditing(null);
    } catch (err) {
      setError(apiErrorMessage(err, t('chooseFailed')));
    } finally {
      setBusy(null);
    }
  };

  if (!view) return error ? <p role="alert" className="text-sm text-danger">{error}</p> : null;
  if (!view.offered) return null;

  const running = assistantBusy(view);

  return (
    <section aria-labelledby="assistant-heading" className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="assistant-heading" className="font-medium">{t('title')}</h2>
        {!locked && !running && (
          <button type="button" className="btn-secondary" onClick={start} disabled={busy === 'start'}>
            {view.status ? t('runAgain') : t('ask')}
          </button>
        )}
      </div>
      <p className="text-sm text-text-muted">{t('intro')}</p>

      {running && <p role="status" aria-busy="true" className="notice notice-info text-sm">{t('running')}</p>}
      {view.status === 'FAILED' && <p role="alert" className="notice notice-danger text-sm">{t('failed')}</p>}
      {view.status === 'SUCCESS' && view.comments.length === 0 && <p className="text-sm text-text-muted">{t('noComments')}</p>}

      <ul className="space-y-3">
        {pendingFirst(view.comments).map((c) => (
          <li key={c.id} className={`rounded border border-border p-3 text-sm space-y-2 ${c.status === 'discarded' ? 'opacity-60' : ''}`}>
            <p className="flex flex-wrap gap-2 text-xs">
              <span className="badge badge-neutral">{t.has(`kinds.${c.kind}`) ? t(`kinds.${c.kind}`) : c.kind}</span>
              {c.section && <span className="text-text-muted">{c.section}</span>}
              {c.status !== 'pending' && (
                <span className="badge badge-info">{c.status === 'discarded' ? t('chosen.discarded') : c.status === 'edited' ? t('chosen.edited') : t('chosen.kept')}</span>
              )}
            </p>

            {editing?.id === c.id ? (
              <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); choose(c, 'edit', editing.text); }}>
                <label htmlFor={`edit-${c.id}`} className="sr-only">{t('editLabel')}</label>
                <textarea id={`edit-${c.id}`} className="input-base w-full font-sans" rows={5} value={editing.text}
                  onChange={(e) => setEditing({ id: c.id, text: e.target.value })} />
                <div className="flex gap-2">
                  <button type="submit" className="btn-primary" disabled={busy === c.id || !editing.text.trim()}>{t('keepEdited')}</button>
                  <button type="button" className="btn-ghost" onClick={() => setEditing(null)}>{t('cancel')}</button>
                </div>
              </form>
            ) : (
              <>
                <p className="whitespace-pre-line">{c.edited_text ?? c.content}</p>
                {c.evidence_quote && (
                  <blockquote className="border-l-2 border-border pl-3 text-text-muted">{t('quote', { quote: c.evidence_quote })}</blockquote>
                )}
                {!locked && c.status === 'pending' && (
                  <div className="flex flex-wrap gap-2">
                    <button type="button" className="btn-secondary" disabled={busy === c.id} onClick={() => choose(c, 'keep')}>{t('keep')}</button>
                    <button type="button" className="btn-secondary" disabled={busy === c.id}
                      onClick={() => setEditing({ id: c.id, text: c.content })}>{t('edit')}</button>
                    <button type="button" className="btn-ghost" disabled={busy === c.id} onClick={() => choose(c, 'discard')}>{t('discard')}</button>
                  </div>
                )}
              </>
            )}
          </li>
        ))}
      </ul>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </section>
  );
}
