'use client';

/**
 * The actions desk review allows now (SPEC-editorial-workflow R3, R4).
 * Reject and return send the author a message: pick a template (and, for a
 * return, the reasons), edit the text it fills in, then send. The text is
 * stored and emailed exactly as sent.
 */
import { useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { useConfirm } from '@/components/ConfirmDialog';
import { apiErrorMessage } from '@/lib/api';
import { type DeskAction, type DeskContext, deskActions, templatesFor } from '@/lib/workflow';
import { workflowApi } from '@/lib/workflow-api';

interface Props {
  manuscriptId: string;
  context: DeskContext;
  onDone: () => void;
}

export default function DeskActions({ manuscriptId, context, onDone }: Props) {
  const t = useTranslations('editorial.desk');
  const confirm = useConfirm();
  const te = useTranslations('editorial');
  const actions = deskActions(context.actions);
  const router = useRouter();
  const [open, setOpen] = useState<DeskAction | null>(null);
  const [templateId, setTemplateId] = useState('');
  const [reasons, setReasons] = useState<string[]>([]);
  const [body, setBody] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The last text the template gave; refilled only while the editor hasn't changed it.
  const rendered = useRef('');

  const start = (a: DeskAction) => {
    setOpen(a);
    setTemplateId('');
    setReasons([]);
    setBody('');
    rendered.current = '';
    setError(null);
  };

  const fill = async (id: string, picked: string[]) => {
    if (!id) return;
    try {
      const { data } = await workflowApi.render(manuscriptId, id, picked);
      setBody((current) => (current === rendered.current ? data.text : current));
      rendered.current = data.text;
    } catch (err) {
      setError(apiErrorMessage(err, t('fillFailed')));
    }
  };

  const perform = async (a: DeskAction) => {
    const final = a.id === 'desk_reject'
      ? t('confirmReject')
      : a.id === 'go_to_decision'
        ? t('confirmDecision')
        : null;
    if (final && !(await confirm({ title: final, danger: a.id === 'desk_reject' }))) return;
    setBusy(true);
    setError(null);
    try {
      if (a.id === 'desk_reject') await workflowApi.reject(manuscriptId, templateId, body);
      else if (a.id === 'return') await workflowApi.return(manuscriptId, templateId, body, reasons);
      else if (a.id === 'go_to_decision') {
        await workflowApi.goToDecision(manuscriptId);
        router.push(`/dashboard/manuscripts/${manuscriptId}/decision`);
        return;
      }
      else if (a.id === 'send_to_review') {
        await workflowApi.sendToReview(manuscriptId);
        // Next: confirm the review copy and invite reviewers (peer-review P8)
        router.push(`/dashboard/manuscripts/${manuscriptId}/review-rounds`);
        return;
      }
      setOpen(null);
      onDone();
    } catch (err) {
      setError(apiErrorMessage(err, te('failed')));
    } finally {
      setBusy(false);
    }
  };

  if (actions.length === 0) {
    return <p className="text-sm text-text-muted">{t('none')}</p>;
  }

  return (
    <section aria-labelledby="actions-heading" className="space-y-3">
      <h3 id="actions-heading" className="font-medium">{t('actionsTitle')}</h3>
      <div className="flex flex-wrap gap-2">
        {actions.map((a) => (
          <button key={a.id} type="button"
            className={open?.id === a.id ? 'btn-primary' : 'btn-secondary'}
            aria-expanded={open?.id === a.id}
            onClick={() => (a.message ? start(a) : perform(a))} disabled={busy}>
            {t(`actions.${a.id}.label`)}
          </button>
        ))}
      </div>

      {open?.message && (
        <form className="space-y-3 rounded border border-border p-4"
          onSubmit={(e) => { e.preventDefault(); perform(open); }}>
          <p className="text-sm text-text-muted">{t(`actions.${open.id}.hint`)}</p>
          <div>
            <label htmlFor="desk-template" className="label-base">{t('template')}</label>
            <select id="desk-template" className="input-base w-full" value={templateId}
              onChange={(e) => { setTemplateId(e.target.value); fill(e.target.value, reasons); }}>
              <option value="">{te('choose')}</option>
              {templatesFor(context.templates, open.message).map((tpl) => (
                <option key={tpl.id} value={tpl.id}>{tpl.label}</option>
              ))}
            </select>
          </div>
          {open.message === 'RETURN' && (
            <fieldset>
              <legend className="label-base">{t('reasons')}</legend>
              <div className="grid gap-1 sm:grid-cols-2 text-sm">
                {context.reasons.map((r) => (
                  <label key={r.id} className="flex items-center gap-2">
                    <input type="checkbox" checked={reasons.includes(r.id)}
                      onChange={(e) => {
                        const next = e.target.checked ? [...reasons, r.id] : reasons.filter((x) => x !== r.id);
                        setReasons(next);
                        fill(templateId, next);
                      }} />
                    {r.label}
                  </label>
                ))}
              </div>
            </fieldset>
          )}
          <div>
            <label htmlFor="desk-body" className="label-base">{t('body')}</label>
            <textarea id="desk-body" className="input-base w-full font-sans" rows={12} value={body}
              onChange={(e) => setBody(e.target.value)}
              placeholder={t('bodyPlaceholder')} />
            <p className="text-xs text-text-muted mt-1">{t('bodyHelp')}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="submit" className="btn-primary"
              disabled={busy || !templateId || !body.trim() || (open.message === 'RETURN' && reasons.length === 0)}>
              {busy ? t('sending') : open.message === 'RETURN' ? t('sendReturn') : t('sendReject')}
            </button>
            <button type="button" className="btn-ghost" onClick={() => setOpen(null)}>{t('cancel')}</button>
          </div>
        </form>
      )}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </section>
  );
}
