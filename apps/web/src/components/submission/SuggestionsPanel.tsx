'use client';

/**
 * "Fill in from my file" (SPEC-submissions AI section). The author starts a
 * run; its answer comes back as suggestions next to each field. Nothing is
 * written to the draft until the author accepts, edits or discards each one.
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import { refusalMessage } from '@/lib/ai-runs';
import type { Draft, Suggestions } from '@/lib/submissions';
import { submissionsApi } from '@/lib/submissions-api';

type Action = 'accept' | 'edit' | 'discard';
const POLL_MS = 3000;
const POLL_LIMIT = 40; // two minutes

export default function SuggestionsPanel({ draft, reload }: { draft: Draft; reload: () => Promise<void> }) {
  const t = useTranslations('submissions.suggestions');
  const tai = useTranslations('ai');
  const [suggestions, setSuggestions] = useState<Suggestions | null>(null);
  const [state, setState] = useState<'idle' | 'running' | 'ready' | 'done'>('idle');
  const [error, setError] = useState<string | null>(null);
  const [texts, setTexts] = useState<Record<string, { action: Action; value: string }>>({});
  const [people, setPeople] = useState<boolean[]>([]);
  const [refs, setRefs] = useState<boolean[]>([]);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const show = (s: Suggestions) => {
    setSuggestions(s);
    setTexts({
      title: { action: 'accept', value: s.title ?? '' },
      abstract: { action: 'accept', value: s.abstract ?? '' },
      keywords: { action: 'accept', value: s.keywords.join(', ') },
    });
    setPeople(s.contributors.map(() => true));
    setRefs(s.references.map(() => true));
    setState(s.disposition === 'PENDING' ? 'ready' : 'done');
  };

  useEffect(() => {
    submissionsApi.suggestions(draft.id).then((r) => show(r.data)).catch(() => {});
    return () => { if (timer.current) clearTimeout(timer.current); };
  }, [draft.id]);

  const poll = (left: number, since: string | null) => {
    timer.current = setTimeout(async () => {
      try {
        const r = await submissionsApi.suggestions(draft.id);
        if (r.data.run_id !== since) return show(r.data);
      } catch { /* not ready yet */ }
      if (left > 0) poll(left - 1, since);
      else {
        setState('idle');
        setError(t('notArrived'));
      }
    }, POLL_MS);
  };

  const start = async () => {
    setError(null);
    setState('running');
    try {
      await submissionsApi.extract(draft.id);
      poll(POLL_LIMIT, suggestions?.run_id ?? null);
    } catch (err) {
      setState('idle');
      setError(refusalMessage(err, tai) ?? apiErrorMessage(err, t('startFailed')));
    }
  };

  const apply = async () => {
    if (!suggestions) return;
    const choice = (field: string) => {
      const entry = texts[field];
      if (!entry || entry.action === 'discard') return { action: 'discard' };
      if (entry.action === 'accept') return { action: 'accept' };
      return { action: 'edit', value: field === 'keywords' ? entry.value.split(',').map((k) => k.trim()).filter(Boolean) : entry.value };
    };
    try {
      await submissionsApi.reviewSuggestions(draft.id, suggestions.run_id, {
        title: choice('title'),
        abstract: choice('abstract'),
        keywords: choice('keywords'),
        contributors: people.map((keep) => ({ action: keep ? 'accept' : 'discard' })),
        references: refs.map((keep) => ({ action: keep ? 'accept' : 'discard' })),
      });
      setState('done');
      await reload();
    } catch (err) {
      setError(apiErrorMessage(err, t('applyFailed')));
    }
  };

  const textRow = (field: 'title' | 'abstract' | 'keywords', label: string) => {
    const suggested = field === 'keywords' ? suggestions?.keywords.join(', ') : suggestions?.[field];
    const entry = texts[field];
    if (!suggested || !entry) return null;
    return (
      <fieldset className="border-t border-border-subtle pt-3">
        <legend className="text-sm font-medium">{label}</legend>
        <div className="flex gap-3 text-sm my-2">
          {(['accept', 'edit', 'discard'] as Action[]).map((a) => (
            <label key={a} className="flex items-center gap-1">
              <input type="radio" name={`s-${field}`} checked={entry.action === a}
                onChange={() => setTexts({ ...texts, [field]: { ...entry, action: a } })} />
              {a === 'accept' ? t('use') : a === 'edit' ? t('edit') : t('discard')}
            </label>
          ))}
        </div>
        {entry.action === 'edit' ? (
          <textarea aria-label={t('editLabel', { field: label.toLowerCase() })} className="input-base w-full text-sm" rows={field === 'abstract' ? 5 : 2}
            value={entry.value} onChange={(e) => setTexts({ ...texts, [field]: { ...entry, value: e.target.value } })} />
        ) : (
          <p className="text-sm text-text-muted whitespace-pre-line">{suggested}</p>
        )}
      </fieldset>
    );
  };

  return (
    <div className="rounded border border-border p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="font-medium">{t('title')}</p>
          <p className="text-xs text-text-muted">{t('help')}</p>
        </div>
        {state !== 'running' && state !== 'ready' && (
          <button type="button" className="btn-secondary text-sm" onClick={start}>
            {suggestions ? t('again') : t('title')}
          </button>
        )}
      </div>
      {state === 'running' && <p role="status" className="text-sm text-text-muted">{t('reading')}</p>}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      {state === 'done' && <p role="status" className="text-sm text-text-muted">{t('applied')}</p>}

      {state === 'ready' && suggestions && (
        <div className="space-y-3">
          {textRow('title', t('fieldTitle'))}
          {textRow('abstract', t('fieldAbstract'))}
          {textRow('keywords', t('fieldKeywords'))}
          {suggestions.contributors.length > 0 && (
            <fieldset className="border-t border-border-subtle pt-3">
              <legend className="text-sm font-medium">{t('authors')}</legend>
              {suggestions.contributors.map((c, i) => (
                <label key={i} className="flex items-start gap-2 text-sm mt-1">
                  <input type="checkbox" checked={people[i]} onChange={() => setPeople(people.map((v, k) => (k === i ? !v : v)))} />
                  <span>
                    {c.display_name}
                    {c.affiliations.length > 0 && <span className="text-text-muted"> — {c.affiliations.join('; ')}</span>}
                  </span>
                </label>
              ))}
            </fieldset>
          )}
          {suggestions.references.length > 0 && (
            <fieldset className="border-t border-border-subtle pt-3">
              <legend className="text-sm font-medium">{t('references')}</legend>
              {suggestions.references.map((r, i) => (
                <label key={i} className="flex items-start gap-2 text-xs mt-1">
                  <input type="checkbox" checked={refs[i]} onChange={() => setRefs(refs.map((v, k) => (k === i ? !v : v)))} />
                  <span>{r}</span>
                </label>
              ))}
            </fieldset>
          )}
          <button type="button" className="btn-primary text-sm" onClick={apply}>{t('apply')}</button>
        </div>
      )}
    </div>
  );
}
