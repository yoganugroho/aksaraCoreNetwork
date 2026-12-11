'use client';

/**
 * A journal's AI page (SPEC-ai-gateway R3, R4; task G10). Managers add,
 * test and remove the journal's provider keys and choose the default;
 * managers and editors-in-chief read the AI ledger with monthly totals.
 * The API decides who sees what: a 403 on the keys hides that section.
 */

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { useDates } from '@/i18n/hooks';
import PageHeader from '@/components/PageHeader';
import { useDemoStatus } from '@/components/demo/useDemoStatus';
import {
  ArrowLeftIcon,
  CheckCircleIcon,
  PlusIcon,
  StarIcon,
  TrashIcon,
  XCircleIcon,
} from '@heroicons/react/24/outline';
import {
  AIRunMonthlyTotal,
  AIRunRead,
  AIRunStatus,
  aiRunsApi,
  apiErrorMessage,
  httpStatus,
  JournalAIProviderConfigRead,
  journalAIProvidersApi,
  JournalRead,
  journalSettingsApi,
  journalsApi,
} from '@/lib/api';
import {
  AI_PROVIDERS,
  AI_RUNS_PAGE_SIZE,
  assistantLabel,
  costUsd,
  monthStart,
  providerLabel,
  refusalReason,
  RUN_STATUSES,
} from '@/lib/ai-runs';

type LoadState = 'loading' | 'ready' | 'forbidden' | 'not-found' | 'error';
type Assistant = { id: string; name: string };

/** A date input's value as the API's inclusive start / exclusive end. */
function dayStart(day: string): string {
  return `${day}T00:00:00Z`;
}
function dayAfter(day: string): string {
  const d = new Date(`${day}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString();
}

const EMPTY_FORM = { provider: 'openai', api_key: '', base_url: '', preferred_model: '', is_default: false };

export default function JournalAIPage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations('journalAi');
  const ta = useTranslations('ai');
  const td = useTranslations('demo');
  // The sample journal's keys would be every visitor's (the API refuses them too)
  const demo = useDemoStatus();
  const { dateTime, month, number, usd } = useDates();
  const cost = (value: string | number | null) => {
    const n = costUsd(value);
    return n === null ? ta('unknownCost') : usd(n);
  };

  const [journal, setJournal] = useState<JournalRead | null>(null);
  const [assistants, setAssistants] = useState<Assistant[]>([]);
  const [loadState, setLoadState] = useState<LoadState>('loading');
  const [loadError, setLoadError] = useState('');

  // Keys: null while unknown, false when the API says this user can't manage them
  const [keys, setKeys] = useState<JournalAIProviderConfigRead[] | false | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState(EMPTY_FORM);
  const [formError, setFormError] = useState('');
  const [isSaving, setIsSaving] = useState(false);
  const [keyError, setKeyError] = useState('');
  const [testResults, setTestResults] = useState<Record<string, 'ok' | 'error' | 'testing'>>({});
  const [deleteConfirm, setDeleteConfirm] = useState<string | null>(null);

  // Ledger
  const [runs, setRuns] = useState<AIRunRead[]>([]);
  const [totals, setTotals] = useState<AIRunMonthlyTotal[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [filters, setFilters] = useState({ assistant: '', status: '', from: '', to: '' });
  const [ledgerError, setLedgerError] = useState('');
  const [isLoadingMore, setIsLoadingMore] = useState(false);

  const ledgerParams = useCallback(
    (before?: string) => ({
      limit: AI_RUNS_PAGE_SIZE,
      ...(filters.assistant ? { assistant: filters.assistant } : {}),
      ...(filters.status ? { status: filters.status as AIRunStatus } : {}),
      ...(filters.from ? { from: dayStart(filters.from) } : {}),
      ...(filters.to ? { to: dayAfter(filters.to) } : {}),
      ...(before ? { before } : {}),
    }),
    [filters],
  );

  const loadKeys = useCallback(async () => {
    try {
      const res = await journalAIProvidersApi.list(id);
      setKeys(res.data.items);
    } catch (err) {
      if (httpStatus(err) === 403) setKeys(false);
      else setKeyError(apiErrorMessage(err, t('keysFailed')));
    }
  }, [id, t]);

  // The journal, the catalog and the keys: once
  useEffect(() => {
    (async () => {
      try {
        const [journalRes, catalogRes] = await Promise.all([
          journalsApi.get(id),
          journalSettingsApi.catalog(),
        ]);
        setJournal(journalRes.data);
        setAssistants(catalogRes.data.assistants);
      } catch (err) {
        const status = httpStatus(err);
        if (status === 404 || status === 422) setLoadState('not-found');
        else {
          setLoadError(apiErrorMessage(err, t('journalFailed')));
          setLoadState('error');
        }
        return;
      }
      loadKeys();
    })();
  }, [id, loadKeys, t]);

  // The ledger's first page, again whenever the filters change
  useEffect(() => {
    (async () => {
      setLedgerError('');
      try {
        const res = await aiRunsApi.listJournal(id, ledgerParams());
        setRuns(res.data.items);
        setTotals(res.data.totals);
        setCursor(res.data.next_cursor);
        setLoadState((s) => (s === 'not-found' || s === 'error' ? s : 'ready'));
      } catch (err) {
        const status = httpStatus(err);
        if (status === 403) setLoadState('forbidden');
        else if (status === 404 || status === 422) setLoadState('not-found');
        else setLedgerError(apiErrorMessage(err, t('ledgerFailed')));
        setLoadState((s) => (s === 'loading' ? 'ready' : s));
      }
    })();
  }, [id, ledgerParams, t]);

  const loadMore = async () => {
    if (cursor === null) return;
    setIsLoadingMore(true);
    try {
      const res = await aiRunsApi.listJournal(id, ledgerParams(cursor));
      setRuns((prev) => [...prev, ...res.data.items]);
      setCursor(res.data.next_cursor);
    } catch (err) {
      setLedgerError(apiErrorMessage(err, t('moreFailed')));
    } finally {
      setIsLoadingMore(false);
    }
  };

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError('');
    if (form.provider !== 'ollama' && !form.api_key.trim()) {
      setFormError(t('keyRequired'));
      return;
    }
    setIsSaving(true);
    try {
      await journalAIProvidersApi.add(id, {
        provider: form.provider,
        api_key: form.api_key || 'ollama-no-key',
        base_url: form.base_url || undefined,
        preferred_model: form.preferred_model || undefined,
        is_default: form.is_default,
      });
      setForm(EMPTY_FORM);
      setShowForm(false);
      await loadKeys();
    } catch (err) {
      setFormError(apiErrorMessage(err, t('saveFailed')));
    } finally {
      setIsSaving(false);
    }
  };

  const handleTest = async (configId: string) => {
    setTestResults((prev) => ({ ...prev, [configId]: 'testing' }));
    try {
      const { data } = await journalAIProvidersApi.test(id, configId);
      setTestResults((prev) => ({ ...prev, [configId]: data.status === 'ok' ? 'ok' : 'error' }));
    } catch {
      setTestResults((prev) => ({ ...prev, [configId]: 'error' }));
    }
  };

  const handleDefault = async (configId: string) => {
    setKeyError('');
    try {
      await journalAIProvidersApi.makeDefault(id, configId);
      await loadKeys();
    } catch (err) {
      setKeyError(apiErrorMessage(err, t('defaultFailed')));
    }
  };

  const handleDelete = async (configId: string) => {
    setKeyError('');
    try {
      await journalAIProvidersApi.delete(id, configId);
      setDeleteConfirm(null);
      await loadKeys(); // the default may have moved
    } catch (err) {
      setKeyError(apiErrorMessage(err, t('removeFailed')));
    }
  };

  const backLink = (
    <Link href="/dashboard/journal-specs" className="btn-ghost text-sm inline-flex items-center gap-2 px-2 py-2">
      <ArrowLeftIcon className="w-4 h-4" /> {t('back')}
    </Link>
  );

  if (loadState === 'loading') {
    return (
      <div className="page space-y-3">
        {[1, 2, 3].map((i) => (
          <div key={i} className="card p-5"><div className="skeleton h-6 w-full rounded" /></div>
        ))}
      </div>
    );
  }

  if (loadState !== 'ready') {
    const message = loadState === 'forbidden' ? t('forbidden') : loadState === 'not-found' ? t('notFound') : loadError;
    return (
      <div className="page">
        {backLink}
        <div className="card p-8 mt-4 text-center">
          <p className="font-medium text-text mb-1">
            {loadState === 'forbidden' ? t('forbiddenTitle') : loadState === 'not-found' ? t('notFoundTitle') : t('errorTitle')}
          </p>
          <p role="alert" className="text-sm text-text-subtle">{message}</p>
        </div>
      </div>
    );
  }

  const selectedProvider = AI_PROVIDERS.find((p) => p.value === form.provider);

  return (
    <div className="page">
      {backLink}
      <PageHeader
        className="mt-4 mb-6"
        eyebrow={journal?.name}
        title={t('title')}
        description={t('description')}
      />

      {/* ── Keys (managers only) ───────────────────────────────────────── */}
      {keys !== false && (
        <section className="mb-10" aria-labelledby="keys-heading">
          <div className="flex items-center justify-between mb-3">
            <h2 id="keys-heading" className="font-semibold text-text">{t('keys')}</h2>
            {!demo.enabled && (
              <button onClick={() => setShowForm((s) => !s)} className="btn-primary flex items-center gap-2 text-sm">
                <PlusIcon className="w-4 h-4" /> {t('addKey')}
              </button>
            )}
          </div>
          <p className="text-sm text-text-muted mb-4">{t('keysHelp')}</p>
          {demo.enabled && <p className="notice notice-info mb-4">{td('keysOff')}</p>}

          {showForm && (
            <form onSubmit={handleAdd} className="card p-6 mb-4 space-y-4">
              <div className="grid sm:grid-cols-2 gap-4">
                <label className="block text-sm font-medium text-text-muted">
                  {t('provider')}
                  <select
                    value={form.provider}
                    onChange={(e) => setForm((f) => ({ ...f, provider: e.target.value, preferred_model: '' }))}
                    className="input-base mt-2"
                  >
                    {AI_PROVIDERS.map((p) => (
                      <option key={p.value} value={p.value}>{p.label}</option>
                    ))}
                  </select>
                </label>
                <label className="block text-sm font-medium text-text-muted">
                  {t('model')}
                  <input
                    list="journal-ai-models"
                    value={form.preferred_model}
                    onChange={(e) => setForm((f) => ({ ...f, preferred_model: e.target.value }))}
                    placeholder={selectedProvider?.models[0]}
                    className="input-base mt-2"
                  />
                  <datalist id="journal-ai-models">
                    {selectedProvider?.models.map((m) => <option key={m} value={m} />)}
                  </datalist>
                </label>
              </div>
              <label className="block text-sm font-medium text-text-muted">
                {t('apiKey')}
                <input
                  type="password"
                  autoComplete="off"
                  value={form.api_key}
                  onChange={(e) => setForm((f) => ({ ...f, api_key: e.target.value }))}
                  placeholder={selectedProvider?.placeholder || ta('noKeyNeeded')}
                  className="input-base mt-2"
                />
              </label>
              <label className="block text-sm font-medium text-text-muted">
                {t('baseUrl')} <span className="font-normal text-text-subtle">{t('optional')}</span>
                <input
                  value={form.base_url}
                  onChange={(e) => setForm((f) => ({ ...f, base_url: e.target.value }))}
                  className="input-base mt-2"
                />
              </label>
              <label className="flex items-center gap-2 text-sm text-text-muted">
                <input
                  type="checkbox"
                  checked={form.is_default}
                  onChange={(e) => setForm((f) => ({ ...f, is_default: e.target.checked }))}
                />
                {t('makeDefaultCheck')}
              </label>
              {formError && <p role="alert" className="text-sm text-danger">{formError}</p>}
              <div className="flex gap-2">
                <button type="submit" disabled={isSaving} className="btn-primary text-sm px-4 py-2">
                  {isSaving ? t('saving') : t('saveKey')}
                </button>
                <button type="button" onClick={() => setShowForm(false)} className="btn-ghost text-sm px-4 py-2">
                  {t('cancel')}
                </button>
              </div>
            </form>
          )}

          {keyError && <p role="alert" className="text-sm text-danger mb-3">{keyError}</p>}

          {keys === null ? (
            <div className="card p-5"><div className="skeleton h-6 w-full rounded" /></div>
          ) : keys.length === 0 ? (
            <div className="card p-8 text-center">
              <p className="text-sm text-text-subtle">{t('noKeys')}</p>
            </div>
          ) : (
            <ul className="card divide-y divide-border-subtle">
              {keys.map((k) => (
                <li key={k.id} className="px-5 py-4 flex flex-col sm:flex-row sm:items-center gap-3">
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium text-text flex items-center gap-2">
                      {providerLabel(k.provider)}
                      {k.is_default && (
                        <span className="text-xs px-2 py-0.5 rounded bg-brand/10 text-brand">{t('default')}</span>
                      )}
                      {!k.is_active && <span className="text-xs text-text-subtle">{t('inactive')}</span>}
                    </p>
                    <p className="text-xs text-text-subtle mt-0.5">
                      {k.preferred_model || t('providerDefaultModel')}
                      {k.key_last4 && t('keyEnding', { last4: k.key_last4 })}
                      {k.base_url && <> · {k.base_url}</>}
                    </p>
                  </div>
                  <div className="flex items-center gap-2 flex-shrink-0">
                    {testResults[k.id] === 'ok' && <CheckCircleIcon className="w-5 h-5 text-success" aria-label={t('works')} />}
                    {testResults[k.id] === 'error' && <XCircleIcon className="w-5 h-5 text-danger" aria-label={t('failed')} />}
                    <button onClick={() => handleTest(k.id)} disabled={testResults[k.id] === 'testing'} className="btn-ghost text-xs px-3 py-2">
                      {testResults[k.id] === 'testing' ? t('testing') : t('test')}
                    </button>
                    {!k.is_default && (
                      <button onClick={() => handleDefault(k.id)} className="btn-ghost text-xs px-3 py-2 inline-flex items-center gap-1">
                        <StarIcon className="w-4 h-4" /> {t('makeDefault')}
                      </button>
                    )}
                    {deleteConfirm === k.id ? (
                      <>
                        <button onClick={() => handleDelete(k.id)} className="btn-ghost text-xs px-3 py-2 text-danger">{t('remove')}</button>
                        <button onClick={() => setDeleteConfirm(null)} className="btn-ghost text-xs px-3 py-2">{t('keep')}</button>
                      </>
                    ) : (
                      <button onClick={() => setDeleteConfirm(k.id)} className="btn-ghost text-xs px-2 py-2" title={t('removeKey')} aria-label={t('removeKey')}>
                        <TrashIcon className="w-4 h-4" />
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {/* ── Ledger ─────────────────────────────────────────────────────── */}
      <section aria-labelledby="ledger-heading">
        <h2 id="ledger-heading" className="font-semibold text-text mb-3">{t('ledger')}</h2>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
          <select
            value={filters.assistant}
            onChange={(e) => setFilters((f) => ({ ...f, assistant: e.target.value }))}
            className="input-base"
            aria-label={ta('columns.assistant')}
          >
            <option value="">{t('allAssistants')}</option>
            {assistants.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
          <select
            value={filters.status}
            onChange={(e) => setFilters((f) => ({ ...f, status: e.target.value }))}
            className="input-base"
            aria-label={ta('columns.status')}
          >
            <option value="">{t('allStatuses')}</option>
            {RUN_STATUSES.map((v) => <option key={v} value={v}>{ta(`runStatus.${v}`)}</option>)}
          </select>
          <input
            type="date"
            value={filters.from}
            onChange={(e) => setFilters((f) => ({ ...f, from: e.target.value }))}
            className="input-base"
            aria-label={t('from')}
          />
          <input
            type="date"
            value={filters.to}
            onChange={(e) => setFilters((f) => ({ ...f, to: e.target.value }))}
            className="input-base"
            aria-label={t('to')}
          />
        </div>

        {ledgerError && <p role="alert" className="text-sm text-danger mb-3">{ledgerError}</p>}

        <h3 className="text-sm font-medium text-text-muted mb-2">{t('totals')}</h3>
        {totals.length === 0 ? (
          <div className="card p-6 text-center mb-6"><p className="text-sm text-text-subtle">{t('noRuns')}</p></div>
        ) : (
          <div className="card overflow-x-auto mb-6">
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-text-subtle">
                <tr>
                  <th className="px-4 py-2 font-medium">{t('month')}</th>
                  <th className="px-4 py-2 font-medium">{ta('columns.assistant')}</th>
                  <th className="px-4 py-2 font-medium text-right">{t('runs')}</th>
                  <th className="px-4 py-2 font-medium text-right">{t('tokensInOut')}</th>
                  <th className="px-4 py-2 font-medium text-right">{ta('columns.cost')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {totals.map((row) => (
                  <tr key={`${row.month}-${row.assistant}`}>
                    <td className="px-4 py-2 text-text">{month(monthStart(row.month))}</td>
                    <td className="px-4 py-2 text-text">{assistantLabel(row.assistant, ta, assistants)}</td>
                    <td className="px-4 py-2 text-right text-text">{row.runs}</td>
                    <td className="px-4 py-2 text-right text-text">
                      {ta('tokens', { in: number(row.tokens_in), out: number(row.tokens_out) })}
                    </td>
                    <td className="px-4 py-2 text-right text-text">
                      {cost(row.cost_usd)}
                      {row.runs_without_cost > 0 && (
                        <span className="block text-xs text-text-subtle">
                          {t('unknownCostRuns', { count: row.runs_without_cost })}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <h3 className="text-sm font-medium text-text-muted mb-2">{t('runsNewest')}</h3>
        {runs.length > 0 && (
          <div className="card overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-text-subtle">
                <tr>
                  <th className="px-4 py-2 font-medium">{ta('columns.time')}</th>
                  <th className="px-4 py-2 font-medium">{ta('columns.assistant')}</th>
                  <th className="px-4 py-2 font-medium">{ta('columns.status')}</th>
                  <th className="px-4 py-2 font-medium">{ta('columns.providerModel')}</th>
                  <th className="px-4 py-2 font-medium text-right">{ta('columns.tokens')}</th>
                  <th className="px-4 py-2 font-medium text-right">{ta('columns.cost')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {runs.map((r) => (
                  <tr key={r.id} className="align-top">
                    <td className="px-4 py-2 text-text-subtle whitespace-nowrap">
                      <time dateTime={r.created_at}>{dateTime(r.created_at)}</time>
                    </td>
                    <td className="px-4 py-2 text-text">
                      {assistantLabel(r.assistant, ta, assistants)}
                      {r.manuscript_id && (
                        <Link href={`/dashboard/manuscripts/${r.manuscript_id}`} className="block text-xs text-text-muted underline hover:text-text">
                          {ta('manuscript')}
                        </Link>
                      )}
                    </td>
                    <td className="px-4 py-2 text-text">
                      {ta.has(`runStatus.${r.status}`) ? ta(`runStatus.${r.status}`) : r.status}
                      {r.status === 'REFUSED' && r.reason && (
                        <span className="block text-xs text-text-subtle">{refusalReason(r.reason, ta)}</span>
                      )}
                      {r.status === 'FAILED' && r.reason && (
                        <span className="block text-xs text-text-subtle">{r.reason}</span>
                      )}
                    </td>
                    <td className="px-4 py-2 text-text">
                      {r.provider ? ta('providerModel', { provider: providerLabel(r.provider), model: r.model ?? '—' }) : '—'}
                    </td>
                    <td className="px-4 py-2 text-right text-text whitespace-nowrap">
                      {r.tokens_in === null ? '—' : ta('tokens', { in: r.tokens_in, out: r.tokens_out ?? 0 })}
                    </td>
                    <td className="px-4 py-2 text-right text-text">{r.status === 'SUCCEEDED' ? cost(r.cost_usd) : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {cursor !== null && (
          <div className="mt-4 text-center">
            <button onClick={loadMore} disabled={isLoadingMore} className="btn-ghost text-sm px-4 py-2">
              {isLoadingMore ? ta('loading') : ta('more')}
            </button>
          </div>
        )}
      </section>
    </div>
  );
}
