'use client';

/**
 * The AI submission check (SPEC-editorial-workflow AI section). The editor
 * starts it; the flags are suggestions to keep or discard, one by one. They
 * never change the state or block an action. Shown only when the journal's
 * policy allows the assistant; the server checks again.
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import {
  type FlagChoice,
  type SubmissionCheck,
  choicesComplete,
  flagsByGroup,
  refusalKey,
} from '@/lib/workflow';
import { workflowApi } from '@/lib/workflow-api';

const POLL_MS = 3000;
const POLL_FOR_MS = 120_000;

interface Props {
  manuscriptId: string;
  initial: SubmissionCheck | null;
}

export default function SubmissionCheckPanel({ manuscriptId, initial }: Props) {
  const t = useTranslations('editorial.check');
  const [check, setCheck] = useState<SubmissionCheck | null>(initial);
  const [choices, setChoices] = useState<(FlagChoice | null)[]>([]);
  const [running, setRunning] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    setChoices(check?.choices ?? (check ? check.flags.map(() => null) : []));
  }, [check]);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);

  const run = async () => {
    setError(null);
    setRunning(true);
    const before = check?.run_id;
    const started = Date.now();
    try {
      await workflowApi.runCheck(manuscriptId);
    } catch (err) {
      setRunning(false);
      setError(apiErrorMessage(err, t('startFailed')));
      return;
    }
    const poll = async () => {
      try {
        const { data } = await workflowApi.check(manuscriptId);
        if (data && data.run_id !== before) {
          setCheck(data);
          setRunning(false);
          return;
        }
      } catch {
        // keep trying until the time runs out
      }
      if (Date.now() - started > POLL_FOR_MS) {
        setRunning(false);
        setError(t('takingLong'));
        return;
      }
      timer.current = setTimeout(poll, POLL_MS);
    };
    timer.current = setTimeout(poll, POLL_MS);
  };

  const save = async () => {
    if (!check) return;
    setSaving(true);
    setError(null);
    try {
      await workflowApi.reviewCheck(manuscriptId, check.run_id, choices as FlagChoice[]);
      const { data } = await workflowApi.check(manuscriptId);
      setCheck(data);
    } catch (err) {
      setError(apiErrorMessage(err, t('saveFailed')));
    } finally {
      setSaving(false);
    }
  };

  const reviewed = Boolean(check?.choices);
  const ok = check?.status === 'SUCCEEDED';

  return (
    <section aria-labelledby="check-heading" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="check-heading" className="font-medium">{t('title')}</h3>
        <button type="button" className="btn-secondary text-sm" onClick={run} disabled={running}>
          {running ? t('checking') : check ? t('runAgain') : t('run')}
        </button>
      </div>
      <p className="text-xs text-text-muted">{t('intro')}</p>

      {running && <p role="status" className="text-sm text-text-muted">{t('running')}</p>}
      {check && !ok && (
        <p className="notice notice-warning text-sm">
          {check.status === 'REFUSED' ? t(`refusals.${refusalKey(check.reason)}`) : t('lastFailed')}
        </p>
      )}
      {check && ok && check.flags.length === 0 && (
        <p className="text-sm">{t('nothingFlagged', { version: check.version_number })}</p>
      )}

      {check && ok && check.flags.length > 0 && (
        <div className="space-y-4">
          {flagsByGroup(check.flags).map((g) => (
            <fieldset key={g.key} className="space-y-2">
              <legend className="text-xs font-semibold uppercase text-text-muted">{t(`groups.${g.key}`)}</legend>
              {g.flags.map(({ flag, index }) => (
                <div key={index} className="rounded border border-border p-3 text-sm space-y-2">
                  <p>{flag.message}</p>
                  {flag.evidence && <blockquote className="border-l-2 border-border pl-2 text-text-muted">{flag.evidence}</blockquote>}
                  <div role="radiogroup" aria-label={t('flag', { n: index + 1 })} className="flex gap-4">
                    {(['keep', 'discard'] as const).map((c) => (
                      <label key={c} className="flex items-center gap-1">
                        <input type="radio" name={`flag-${index}`} value={c} disabled={reviewed}
                          checked={choices[index] === c}
                          onChange={() => setChoices(choices.map((x, k) => (k === index ? c : x)))} />
                        {c === 'keep' ? t('keep') : t('discard')}
                      </label>
                    ))}
                  </div>
                </div>
              ))}
            </fieldset>
          ))}
          {reviewed ? (
            <p className="text-sm text-text-muted">{t('saved')}</p>
          ) : (
            <button type="button" className="btn-primary text-sm" onClick={save}
              disabled={saving || !choicesComplete(choices, check.flags.length)}>
              {saving ? t('saving') : t('save')}
            </button>
          )}
        </div>
      )}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </section>
  );
}
