'use client';

/**
 * The review form (SPEC-peer-review R5): recommendation, comments to the
 * author, confidential comments to the editor, the rated questions and PDF
 * attachments. It saves a second after the reviewer stops typing, sending
 * only what changed. Submitting asks for confirmation and freezes it.
 */
import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { useConfirm } from '@/components/ConfirmDialog';
import { apiErrorMessage } from '@/lib/api';
import { type Form, type Paper, type ReviewerFile, appendComment, changes, formOf, missingForSubmit, readOnly } from '@/lib/reviewer';
import { reviewerApi } from '@/lib/reviewer-api';

type SaveState = 'saved' | 'saving' | 'unsaved' | 'failed';

export interface ReviewFormHandle {
  /** Append text to the comments to the author (from the assistant panel). */
  appendToComments: (text: string) => void;
}

interface Props {
  paper: Paper;
  onSubmitted: () => void;
}

const ReviewForm = forwardRef<ReviewFormHandle, Props>(function ReviewForm({ paper, onSubmitted }, ref) {
  const t = useTranslations('reviews.form');
  const confirm = useConfirm();
  const tc = useTranslations('common');
  const locked = readOnly(paper);
  const [form, setForm] = useState<Form>(() => formOf(paper.review));
  const saved = useRef<Form>(formOf(paper.review));
  const [saveState, setSaveState] = useState<SaveState>('saved');
  const [attachments, setAttachments] = useState<ReviewerFile[]>(paper.attachments);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useImperativeHandle(ref, () => ({
    appendToComments: (text) =>
      setForm((f) => ({ ...f, comments_to_author: appendComment(f.comments_to_author, text) })),
  }), []);

  const save = useCallback(async (current: Form) => {
    const diff = changes(saved.current, current);
    if (!diff) {
      setSaveState('saved');
      return true;
    }
    setSaveState('saving');
    try {
      await reviewerApi.save(paper.id, diff);
      saved.current = current;
      setSaveState('saved');
      return true;
    } catch (err) {
      setSaveState('failed');
      setError(apiErrorMessage(err, t('saveFailed')));
      return false;
    }
  }, [paper.id, t]);

  // Autosave a second after the last change
  useEffect(() => {
    if (locked || !changes(saved.current, form)) return;
    setSaveState('unsaved');
    const timer = setTimeout(() => save(form), 1000);
    return () => clearTimeout(timer);
  }, [form, locked, save]);

  const set = <K extends keyof Form>(key: K, value: Form[K]) => setForm((f) => ({ ...f, [key]: value }));

  const attach = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const { data } = await reviewerApi.attach(paper.id, file);
      setAttachments((list) => [...list, data]);
    } catch (err) {
      setError(apiErrorMessage(err, t('attachFailed')));
    } finally {
      setBusy(false);
    }
  };

  const submit = async () => {
    if (!(await confirm({ title: t('confirmSubmit') }))) return;
    setBusy(true);
    setError(null);
    try {
      if (!(await save(form))) return;
      await reviewerApi.submit(paper.id);
      onSubmitted();
    } catch (err) {
      setError(apiErrorMessage(err, t('submitFailed')));
    } finally {
      setBusy(false);
    }
  };

  const missing = missingForSubmit(form);

  return (
    <form className="space-y-6" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      {locked && (
        <p role="status" className="notice notice-info text-sm">
          {paper.status === 'SUBMITTED' ? t('submitted') : t('roundClosed')}
        </p>
      )}

      <fieldset disabled={locked} className="space-y-6">
        <div>
          <label htmlFor="recommendation" className="label-base">{t('recommendation')}</label>
          <select id="recommendation" className="input-base w-full" value={form.recommendation ?? ''}
            onChange={(e) => set('recommendation', e.target.value || null)}>
            <option value="">{t('choose')}</option>
            {paper.recommendations.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
          </select>
        </div>

        <div>
          <label htmlFor="to-author" className="label-base">{t('toAuthor')}</label>
          <textarea id="to-author" className="input-base w-full font-sans" rows={12} value={form.comments_to_author ?? ''}
            onChange={(e) => set('comments_to_author', e.target.value)} />
          <p className="text-xs text-text-muted mt-1">{t('toAuthorHelp')}</p>
        </div>

        <div>
          <label htmlFor="confidential" className="label-base">{t('confidential')}</label>
          <textarea id="confidential" className="input-base w-full font-sans" rows={4} value={form.confidential_comments ?? ''}
            onChange={(e) => set('confidential_comments', e.target.value)} />
          <p className="text-xs text-text-muted mt-1">{t('confidentialHelp')}</p>
        </div>

        {paper.questions.length > 0 && (
          <fieldset className="space-y-3">
            <legend className="label-base">{t('ratings')}</legend>
            {paper.questions.map((q) => (
              <div key={q.id} role="radiogroup" aria-labelledby={`q-${q.id}`} className="space-y-1">
                <p id={`q-${q.id}`} className="text-sm">{q.text}</p>
                <div className="flex flex-wrap gap-3 text-sm">
                  {Array.from({ length: q.scale }, (_, i) => i + 1).map((n) => (
                    <label key={n} className="flex items-center gap-1">
                      <input type="radio" name={`q-${q.id}`} value={n} checked={form.answers[q.id] === n}
                        onChange={() => set('answers', { ...form.answers, [q.id]: n })} />
                      {n}
                    </label>
                  ))}
                </div>
              </div>
            ))}
          </fieldset>
        )}

        <div className="space-y-2">
          <p className="label-base">{t('attachments')}</p>
          {attachments.length === 0 && locked && <p className="text-sm text-text-muted">{t('none')}</p>}
          <ul className="text-sm space-y-1">
            {attachments.map((f) => <li key={f.id}>{f.filename}</li>)}
          </ul>
          {!locked && (
            <div>
              <label htmlFor="attachment" className="btn-secondary cursor-pointer inline-block">{t('addPdf')}</label>
              <input id="attachment" type="file" accept="application/pdf,.pdf" className="sr-only" disabled={busy}
                onChange={(e) => { attach(e.target.files?.[0]); e.target.value = ''; }} />
              <p className="text-xs text-text-muted mt-1">{t('attachHelp')}</p>
            </div>
          )}
        </div>
      </fieldset>

      {!locked && (
        <div className="flex flex-wrap items-center gap-3 border-t border-border pt-4">
          <button type="submit" className="btn-primary" disabled={busy || missing.length > 0}>
            {busy ? t('submitting') : t('submit')}
          </button>
          <span role="status" className="text-sm text-text-muted">
            {saveState === 'saving' ? tc('saving') : saveState === 'unsaved' ? t('unsaved') : saveState === 'failed' ? t('notSaved') : t('allSaved')}
          </span>
          {missing.length > 0 && <span className="text-sm text-text-muted">{missing.map((m) => t(`missing.${m}`)).join(' ')}</span>}
        </div>
      )}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </form>
  );
});

export default ReviewForm;
