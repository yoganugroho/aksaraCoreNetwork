'use client';

import PageHeader from '@/components/PageHeader';
import { useDemoStatus } from '@/components/demo/useDemoStatus';
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { aiProvidersApi, AIProviderConfigRead } from '@/lib/api';
import { AI_PROVIDERS, providerLabel } from '@/lib/ai-runs';
import { useDates } from '@/i18n/hooks';
import {
  PlusIcon,
  TrashIcon,
  CheckCircleIcon,
  XCircleIcon,
  ArrowPathIcon,
  LockClosedIcon,
  CpuChipIcon,
} from '@heroicons/react/24/outline';

export default function ProvidersPage() {
  const { day: formatDate } = useDates();
  const t = useTranslations('providers');
  const ta = useTranslations('ai');
  const td = useTranslations('demo');
  // Demo accounts are shared, so a saved key would be every visitor's (the API refuses it too)
  const demo = useDemoStatus();
  const [configs, setConfigs] = useState<AIProviderConfigRead[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [showForm, setShowForm] = useState(false);
  const [testResults, setTestResults] = useState<Record<string, 'ok' | 'error' | 'testing'>>({});
  const [deleteConfirm, setDeleteConfirm] = useState<string | null>(null);

  const [form, setForm] = useState({
    provider: 'openai',
    api_key: '',
    base_url: '',
    preferred_model: '',
  });
  const [formError, setFormError] = useState('');
  const [isSaving, setIsSaving] = useState(false);

  const loadConfigs = useCallback(async () => {
    try {
      const { data } = await aiProvidersApi.list();
      setConfigs(data.items);
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => { loadConfigs(); }, [loadConfigs]);

  const selectedProvider = AI_PROVIDERS.find((p) => p.value === form.provider);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError('');
    if (form.provider !== 'ollama' && !form.api_key.trim()) {
      setFormError(t('keyRequired'));
      return;
    }

    setIsSaving(true);
    try {
      await aiProvidersApi.upsert({
        provider: form.provider,
        api_key: form.api_key || 'ollama-no-key',
        base_url: form.base_url || undefined,
        preferred_model: form.preferred_model || undefined,
      });
      setForm({ provider: 'openai', api_key: '', base_url: '', preferred_model: '' });
      setShowForm(false);
      await loadConfigs();
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: { detail?: string } | string } } })
        ?.response?.data?.detail;
      setFormError(typeof detail === 'object' ? detail?.detail || t('saveFailed') : detail || t('saveFailed'));
    } finally {
      setIsSaving(false);
    }
  };

  const handleTest = async (id: string) => {
    setTestResults((prev) => ({ ...prev, [id]: 'testing' }));
    try {
      const { data } = await aiProvidersApi.test(id);
      setTestResults((prev) => ({ ...prev, [id]: data.status === 'ok' ? 'ok' : 'error' }));
    } catch {
      setTestResults((prev) => ({ ...prev, [id]: 'error' }));
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await aiProvidersApi.delete(id);
      setDeleteConfirm(null);
      setConfigs((prev) => prev.filter((c) => c.id !== id));
    } catch { /* ignore */ }
  };

  return (
    <div className="page-narrow">
      <PageHeader
        className="mb-8"
        eyebrow={t('eyebrow')}
        title={t('title')}
        description={
          <>
            {t('description')}{' '}
            <Link href="/dashboard/ai-runs" className="link">{t('myRuns')}</Link>
          </>
        }
        actions={
          demo.enabled ? undefined : (
            <button onClick={() => setShowForm((s) => !s)} className="btn-primary flex items-center gap-2 text-sm">
              <PlusIcon className="w-4 h-4" aria-hidden />
              {t('add')}
            </button>
          )
        }
      />

      {demo.enabled && <p className="notice notice-info mb-6">{td('keysOff')}</p>}

      {/* Security notice */}
      <div className="flex items-start gap-3 p-4 rounded-md mb-6 text-sm bg-brand/10 border border-brand/30 text-text-muted">
        <LockClosedIcon className="w-4 h-4 mt-0.5 flex-shrink-0 text-brand" />
        <p>{t.rich('security', { strong: (c) => <strong className="text-text">{c}</strong> })}</p>
      </div>

      {/* Add provider form */}
      {showForm && (
        <div className="card p-6 mb-6 animate-fade-in">
          <h2 className="font-semibold text-text mb-4">{t('formTitle')}</h2>
          <form onSubmit={handleSave} id="add-provider-form" className="space-y-4">
            {/* Provider select */}
            <div>
              <label className="block text-sm font-medium mb-2 text-text-muted">
                {t('provider')}
              </label>
              <select
                id="provider-select"
                value={form.provider}
                onChange={(e) => setForm((f) => ({ ...f, provider: e.target.value, preferred_model: '' }))}
                className="input-base appearance-none"
              >
                {AI_PROVIDERS.map((p) => (
                  <option key={p.value} value={p.value}>{p.label}</option>
                ))}
              </select>
            </div>

            {/* API key */}
            <div>
              <label className="block text-sm font-medium mb-2 text-text-muted">
                {t('apiKey')} {form.provider === 'ollama' && <span className="text-text-muted">{t('ollamaNoKey')}</span>}
              </label>
              <input
                id="api-key-input"
                type="password"
                value={form.api_key}
                onChange={(e) => setForm((f) => ({ ...f, api_key: e.target.value }))}
                placeholder={selectedProvider?.placeholder || ta('noKeyNeeded')}
                required={form.provider !== 'ollama'}
                className="input-base"
              />
            </div>

            {/* Preferred model */}
            <div>
              <label className="block text-sm font-medium mb-2 text-text-muted">
                {t('defaultModel')}
              </label>
              <select
                id="model-select"
                value={form.preferred_model}
                onChange={(e) => setForm((f) => ({ ...f, preferred_model: e.target.value }))}
                className="input-base appearance-none"
              >
                <option value="">{t('auto')}</option>
                {selectedProvider?.models.map((m) => (
                  <option key={m} value={m}>{m}</option>
                ))}
              </select>
            </div>

            {/* Base URL (only show for Azure/Ollama) */}
            {(form.provider === 'ollama' || form.provider === 'azure_openai') && (
              <div>
                <label className="block text-sm font-medium mb-2 text-text-muted">
                  {t('baseUrl')} {form.provider === 'ollama' && <span className="text-text-muted">{t('ollamaDefault')}</span>}
                </label>
                <input
                  id="base-url-input"
                  type="url"
                  value={form.base_url}
                  onChange={(e) => setForm((f) => ({ ...f, base_url: e.target.value }))}
                  placeholder={form.provider === 'ollama' ? 'http://localhost:11434' : 'https://your-resource.openai.azure.com'}
                  className="input-base"
                />
              </div>
            )}

            {formError && (
              <p className="text-sm text-danger">{formError}</p>
            )}

            <div className="flex gap-3">
              <button type="submit" disabled={isSaving} className="btn-primary flex items-center gap-2 text-sm">
                {isSaving ? <ArrowPathIcon className="w-4 h-4 animate-spin" /> : null}
                {t('save')}
              </button>
              <button type="button" onClick={() => setShowForm(false)} className="btn-secondary text-sm">
                {t('cancel')}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Provider list */}
      {isLoading ? (
        <div className="space-y-3">
          {[1, 2].map((i) => (
            <div key={i} className="card p-5"><div className="skeleton h-5 w-48 rounded" /></div>
          ))}
        </div>
      ) : configs.length === 0 ? (
        <div className="card p-12 text-center">
          <CpuChipIcon className="w-12 h-12 mx-auto mb-4 text-text-subtle" />
          <p className="font-medium text-text mb-1">{t('empty')}</p>
          <p className="text-sm text-text-muted">{t('emptyHelp')}</p>
        </div>
      ) : (
        <div className="space-y-3">
          {configs.map((config) => {
            const testResult = testResults[config.id];
            return (
              <div key={config.id} className="card p-5 flex items-center gap-4">
                {/* Provider icon */}
                <div className="w-10 h-10 rounded-md flex items-center justify-center flex-shrink-0 bg-surface-sunken">
                  <CpuChipIcon className="w-5 h-5 text-brand" />
                </div>

                {/* Info */}
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 mb-1">
                    <p className="font-medium text-text">{providerLabel(config.provider)}</p>
                    <span className={`badge ${config.is_active ? 'badge-success' : 'badge-neutral'} text-xs`}>
                      {config.is_active ? t('active') : t('inactive')}
                    </span>
                    {testResult === 'ok' && (
                      <span className="badge badge-success text-xs flex items-center gap-1">
                        <CheckCircleIcon className="w-3 h-3" /> {t('connected')}
                      </span>
                    )}
                    {testResult === 'error' && (
                      <span className="badge badge-danger text-xs flex items-center gap-1">
                        <XCircleIcon className="w-3 h-3" /> {t('failed')}
                      </span>
                    )}
                  </div>
                  <div className="flex gap-4 text-xs text-text-muted">
                    {config.preferred_model && <span>{t('model', { model: config.preferred_model })}</span>}
                    {config.base_url && <span>{t('url', { url: config.base_url })}</span>}
                    <span>{t('added', { date: formatDate(config.created_at) })}</span>
                  </div>
                </div>

                {/* Actions */}
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => handleTest(config.id)}
                    disabled={testResult === 'testing'}
                    className="btn-ghost text-xs flex items-center gap-1.5 px-3 py-2"
                    title={t('testTitle')}
                  >
                    {testResult === 'testing' ? (
                      <ArrowPathIcon className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <CheckCircleIcon className="w-3.5 h-3.5" />
                    )}
                    {t('test')}
                  </button>

                  {deleteConfirm === config.id ? (
                    <div className="flex gap-2">
                      <button onClick={() => handleDelete(config.id)} className="btn-danger text-xs px-3 py-2">
                        {t('confirm')}
                      </button>
                      <button onClick={() => setDeleteConfirm(null)} className="btn-ghost text-xs px-3 py-2">
                        {t('cancel')}
                      </button>
                    </div>
                  ) : (
                    <button
                      onClick={() => setDeleteConfirm(config.id)}
                      className="btn-ghost text-xs px-2 py-2"
                      title={t('removeTitle')}
                    >
                      <TrashIcon className="w-4 h-4 text-danger" />
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
