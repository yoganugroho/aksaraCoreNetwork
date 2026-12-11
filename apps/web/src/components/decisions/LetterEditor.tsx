'use client';

/**
 * The decision letter (SPEC-decisions R3, R4; task D7). Pick a type the
 * editor may send, the reviews the letter quotes (by alias) and the due
 * date, then start the letter from the template. The letter is the editor's
 * to edit; "Draft with AI" (only when the journal allows it) and "Start
 * again from the template" replace it. Preview shows it as the author will
 * get it; sending is final, so it asks first.
 */
import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { useConfirm } from '@/components/ConfirmDialog';
import { apiErrorMessage } from '@/lib/api';
import {
  type ContextReview,
  type DecisionType,
  type Draft,
  type DraftFields,
  type Preview,
  type TypeInfo,
  defaultDueDate,
  defaultIncluded,
  isRevision,
  reviewsByRound,
} from '@/lib/decisions';
import { decisionsApi } from '@/lib/decisions-api';
import { filesApi } from '@/lib/submissions-api';

interface Props {
  manuscriptId: string;
  draft: Draft | null;
  reviews: ContextReview[];
  types: TypeInfo[];
  aiOffered: boolean;
  onChange: () => void;
}

function fieldsOf(draft: Draft | null, reviews: ContextReview[], types: TypeInfo[]): DraftFields {
  if (draft) {
    return {
      type: draft.type,
      included_review_ids: draft.included_review_ids,
      revision_due_on: draft.revision_due_on,
      letter_text: draft.letter_text ?? '',
    };
  }
  const type = types.find((t) => t.id === 'MAJOR_REVISION')?.id ?? types[0].id;
  return { type, included_review_ids: defaultIncluded(reviews), revision_due_on: defaultDueDate(type) };
}

export default function LetterEditor({ manuscriptId, draft, reviews, types, aiOffered, onChange }: Props) {
  const t = useTranslations('decisions');
  const confirm = useConfirm();
  const [fields, setFields] = useState<DraftFields>(() => fieldsOf(draft, reviews, types));
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => setFields(fieldsOf(draft, reviews, types)), [draft, reviews, types]);

  const set = (patch: Partial<DraftFields>) => {
    setFields((f) => ({ ...f, ...patch }));
    setPreview(null);
  };

  const pickType = (type: DecisionType) => set({ type, revision_due_on: defaultDueDate(type) });

  const toggleReview = (id: string, on: boolean) =>
    set({
      included_review_ids: on
        ? [...fields.included_review_ids, id]
        : fields.included_review_ids.filter((x) => x !== id),
    });

  const run = async (label: string, action: () => Promise<unknown>, fallback: string) => {
    setBusy(label);
    setError(null);
    try {
      await action();
      onChange();
    } catch (err) {
      setError(apiErrorMessage(err, fallback));
    } finally {
      setBusy(null);
    }
  };

  // The form as the draft's fields; the letter only when asked (null fills the template in again)
  const save = (letter: string | null | undefined = fields.letter_text) =>
    decisionsApi.update(manuscriptId, draft!.id, {
      type: fields.type,
      included_review_ids: fields.included_review_ids,
      revision_due_on: fields.revision_due_on,
      ...(letter === undefined ? {} : { letter_text: letter }),
    });

  const start = () =>
    run('start', () => decisionsApi.create(manuscriptId, {
      type: fields.type,
      included_review_ids: fields.included_review_ids,
      revision_due_on: fields.revision_due_on,
    }), t('letter.startFailed'));

  const fromTemplate = async () => {
    if (!(await confirm({ title: t('letter.confirmTemplate') }))) return;
    run('template', () => save(null), t('letter.templateFailed'));
  };

  const withAI = async () => {
    if (!(await confirm({ title: t('letter.confirmAi') }))) return;
    run('ai', async () => {
      await save(undefined);
      await decisionsApi.aiDraft(manuscriptId, draft!.id);
    }, t('letter.aiFailed'));
  };

  const showPreview = async () => {
    setBusy('preview');
    setError(null);
    try {
      await save();
      const { data } = await decisionsApi.preview(manuscriptId, draft!.id);
      setPreview(data);
    } catch (err) {
      setError(apiErrorMessage(err, t('letter.previewFailed')));
    } finally {
      setBusy(null);
    }
  };

  const send = async () => {
    if (!(await confirm({ title: t('confirmSend', { type: t(`types.${fields.type}`) }), danger: true }))) return;
    run('send', async () => {
      await save();
      await decisionsApi.send(manuscriptId, draft!.id);
    }, t('letter.sendFailed'));
  };

  const attach = (file: File | undefined) => {
    if (!file) return;
    run('attach', () => decisionsApi.attach(manuscriptId, draft!.id, file), t('letter.attachFailed'));
  };

  const download = async (fileId: string) => {
    try {
      const { data } = await filesApi.downloadLink(fileId);
      window.open(filesApi.absolute(data.url), '_blank', 'noopener');
    } catch (err) {
      setError(apiErrorMessage(err, t('fileFailed')));
    }
  };

  return (
    <section aria-labelledby="letter-heading" className="card space-y-5 p-5">
      <h2 id="letter-heading" className="font-display text-lg">{draft ? t('letter.title') : t('letter.start')}</h2>

      <fieldset>
        <legend className="label-base">{t('letter.decision')}</legend>
        <div className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
          {types.map((x) => (
            <label key={x.id} className="flex items-center gap-2">
              <input type="radio" name="decision-type" checked={fields.type === x.id} onChange={() => pickType(x.id)} />
              {t(`types.${x.id}`)}
            </label>
          ))}
        </div>
      </fieldset>

      <fieldset>
        <legend className="label-base">{t('letter.reviews')}</legend>
        <p className="text-xs text-text-muted mb-2">{t('letter.reviewsHelp')}</p>
        {reviews.length === 0 && <p className="text-sm text-text-muted">{t('letter.noReviews')}</p>}
        {reviewsByRound(reviews).map((g) => (
          <div key={g.round} className="text-sm">
            <p className="text-text-muted">{t('letter.round', { number: g.round })}</p>
            {g.reviews.map((r) => (
              <label key={r.review_id} className="flex items-center gap-2">
                <input type="checkbox" checked={fields.included_review_ids.includes(r.review_id)}
                  onChange={(e) => toggleReview(r.review_id, e.target.checked)} />
                {r.alias ?? t('reviewer')} <span className="text-text-muted">({r.reviewer_name})</span>
              </label>
            ))}
          </div>
        ))}
      </fieldset>

      {isRevision(fields.type) && (
        <div>
          <label htmlFor="due" className="label-base">{t('letter.due')}</label>
          <input id="due" type="date" className="input-base" required value={fields.revision_due_on ?? ''}
            onChange={(e) => set({ revision_due_on: e.target.value || null })} />
          <p className="text-xs text-text-muted mt-1">{t('letter.dueHelp')}</p>
        </div>
      )}

      {!draft && (
        <button type="button" className="btn-primary" disabled={busy !== null} onClick={start}>
          {busy === 'start' ? t('letter.starting') : t('letter.startFromTemplate')}
        </button>
      )}

      {draft && (
        <>
          <div>
            <div className="flex flex-wrap items-end justify-between gap-2 mb-1">
              <label htmlFor="letter" className="label-base">{t('letter.letter')}</label>
              <div className="flex flex-wrap gap-2">
                <button type="button" className="btn-ghost" disabled={busy !== null} onClick={fromTemplate}>
                  {busy === 'template' ? t('letter.filling') : t('letter.again')}
                </button>
                {aiOffered && (
                  <button type="button" className="btn-secondary" disabled={busy !== null} onClick={withAI}>
                    {busy === 'ai' ? t('letter.drafting') : t('letter.withAi')}
                  </button>
                )}
              </div>
            </div>
            <textarea id="letter" className="input-base w-full font-sans" rows={18} value={fields.letter_text ?? ''}
              onChange={(e) => set({ letter_text: e.target.value })} />
            <p className="text-xs text-text-muted mt-1">{t('letter.aliasOnly')}</p>
          </div>

          <section aria-labelledby="attachments-heading" className="space-y-2">
            <h3 id="attachments-heading" className="label-base">{t('attachments')}</h3>
            {draft.attachments.length > 0 && (
              <ul className="text-sm space-y-1">
                {draft.attachments.map((f) => (
                  <li key={f.id}>
                    <button type="button" className="link" onClick={() => download(f.id)}>{f.original_filename}</button>
                  </li>
                ))}
              </ul>
            )}
            <input type="file" accept="application/pdf" aria-label={t('letter.addPdf')} className="text-sm"
              disabled={busy !== null} onChange={(e) => { attach(e.target.files?.[0]); e.target.value = ''; }} />
            <p className="text-xs text-text-muted">{t('letter.attachHelp')}</p>
          </section>

          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn-secondary" disabled={busy !== null}
              onClick={() => run('save', () => save(), t('letter.saveFailed'))}>
              {busy === 'save' ? t('letter.saving') : t('letter.save')}
            </button>
            <button type="button" className="btn-secondary" disabled={busy !== null} onClick={showPreview}>
              {busy === 'preview' ? t('letter.preparing') : t('letter.preview')}
            </button>
            <button type="button" className="btn-primary" disabled={busy !== null || !fields.letter_text?.trim()} onClick={send}>
              {busy === 'send' ? t('letter.sending') : t(`sendAs.${fields.type}`)}
            </button>
          </div>
        </>
      )}

      {error && <p role="alert" className="text-sm text-danger">{error}</p>}

      {preview && (
        <section aria-labelledby="preview-heading" className="rounded border border-border p-4 space-y-3">
          <h3 id="preview-heading" className="font-medium">{t('letter.asAuthor')}</h3>
          <p className="text-sm"><span className="text-text-muted">{t('letter.subject')}</span>{preview.subject}</p>
          {preview.revision_due_on && (
            <p className="text-sm"><span className="text-text-muted">{t('letter.revisionDue')}</span>{preview.revision_due_on}</p>
          )}
          <p className="whitespace-pre-line text-sm">{preview.letter_text}</p>
          <p className="text-sm text-text-muted">
            {t('letter.included', { aliases: preview.reviews.length ? preview.reviews.map((r) => r.alias).join(', ') : t('letter.includedNone') })}
            {preview.attachments.length > 0 && t('letter.attachmentsList', { names: preview.attachments.map((f) => f.filename).join(', ') })}
          </p>
        </section>
      )}
    </section>
  );
}
