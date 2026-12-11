'use client';

/**
 * Handling editors of a manuscript (SPEC-editorial-workflow R2). Everyone on
 * staff who sees the manuscript sees the list; an EIC or manager can assign,
 * change the lead and remove, as long as one editor stays.
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage, journalMembersApi, type StaffMember } from '@/lib/api';
import { type Editor, editorCandidates } from '@/lib/workflow';
import { workflowApi } from '@/lib/workflow-api';

interface Props {
  journalId: string;
  manuscriptId: string;
  canManage: boolean;
  /** After an assign, lead change or removal. */
  onChange?: (editors: Editor[]) => void;
  /** Whenever the list is known: on load and after each change. */
  onEditors?: (editors: Editor[]) => void;
}

export default function EditorsControl({ journalId, manuscriptId, canManage, onChange, onEditors }: Props) {
  const t = useTranslations('editorial');
  const tc = useTranslations('common');
  const [editors, setEditors] = useState<Editor[] | null>(null);
  const [staff, setStaff] = useState<StaffMember[]>([]);
  const [pick, setPick] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The latest callback, without refetching when the parent re-renders.
  const report = useRef(onEditors);
  useEffect(() => {
    report.current = onEditors;
  });

  useEffect(() => {
    workflowApi.editors(manuscriptId)
      .then((r) => { setEditors(r.data); report.current?.(r.data); })
      .catch((err) => setError(apiErrorMessage(err, t('editors.loadFailed'))));
    if (canManage) journalMembersApi.list(journalId).then((r) => setStaff(r.data)).catch(() => setStaff([]));
  }, [journalId, manuscriptId, canManage, t]);

  const act = async (call: () => Promise<{ data: Editor[] }>) => {
    setBusy(true);
    setError(null);
    try {
      const { data } = await call();
      setEditors(data);
      setPick('');
      onEditors?.(data);
      onChange?.(data);
    } catch (err) {
      setError(apiErrorMessage(err, t('failed')));
    } finally {
      setBusy(false);
    }
  };

  const candidates = editorCandidates(staff, editors ?? []);

  return (
    <section aria-labelledby="editors-heading" className="space-y-3">
      <h3 id="editors-heading" className="font-medium">{t('editors.title')}</h3>
      {!editors && !error && <p aria-busy="true" className="text-sm text-text-muted">{tc('loading')}</p>}
      {editors && editors.length === 0 && <p className="text-sm text-text-muted">{t('editors.noneYet')}</p>}
      {editors && editors.length > 0 && (
        <ul className="space-y-2 text-sm">
          {editors.map((e) => (
            <li key={e.user_id} className="flex flex-wrap items-center justify-between gap-2">
              <span>
                {e.full_name}
                {e.is_lead && <span className="badge badge-info ml-2">{t('editors.lead')}</span>}
              </span>
              {canManage && (
                <span className="flex gap-1">
                  {!e.is_lead && (
                    <button type="button" className="btn-ghost text-sm" disabled={busy}
                      onClick={() => act(() => workflowApi.makeLead(manuscriptId, e.user_id))}>
                      {t.rich('editors.makeLead', { name: e.full_name, hidden: (c) => <span className="sr-only">{c}</span> })}
                    </button>
                  )}
                  <button type="button" className="btn-ghost text-sm" disabled={busy || editors.length < 2}
                    title={editors.length < 2 ? t('editors.assignAnotherFirst') : undefined}
                    onClick={() => act(() => workflowApi.removeEditor(manuscriptId, e.user_id))}>
                    {t.rich('editors.remove', { name: e.full_name, hidden: (c) => <span className="sr-only">{c}</span> })}
                  </button>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {canManage && (
        <form className="flex flex-wrap items-end gap-2"
          onSubmit={(ev) => { ev.preventDefault(); if (pick) act(() => workflowApi.assign(manuscriptId, pick)); }}>
          <div>
            <label htmlFor="assign-editor" className="label-base">{t('editors.assignLabel')}</label>
            <select id="assign-editor" className="input-base" value={pick} onChange={(e) => setPick(e.target.value)}>
              <option value="">{t('choose')}</option>
              {candidates.map((c) => <option key={c.user_id} value={c.user_id}>{c.full_name}</option>)}
            </select>
          </div>
          <button type="submit" className="btn-secondary" disabled={!pick || busy}>{t('editors.assign')}</button>
          {editors?.length === 0 && (
            <p className="w-full text-xs text-text-muted">{t('editors.firstLeads')}</p>
          )}
        </form>
      )}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </section>
  );
}
