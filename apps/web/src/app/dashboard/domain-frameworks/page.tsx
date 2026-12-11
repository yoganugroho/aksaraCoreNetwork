'use client';

import PageHeader from '@/components/PageHeader';
import { useCallback, useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { domainFrameworksApi, FrameworkRead } from '@/lib/api';
import {
  PlusIcon,
  TrashIcon,
  ChevronDownIcon,
  ChevronUpIcon,
  ArrowDownTrayIcon,
  ArrowUpTrayIcon,
  BeakerIcon,
} from '@heroicons/react/24/outline';

// Severity names are frameworks.severity.<severity>
const SEVERITY_BADGES = {
  major: 'badge-danger',
  minor: 'badge-warning',
  informational: 'badge-info',
};

// ── Criterion Row ─────────────────────────────────────────────────────────

function CriterionRow({
  criterion,
  frameworkId,
  onDelete,
}: {
  criterion: FrameworkRead['criteria'][0];
  frameworkId: string;
  onDelete: () => void;
}) {
  const t = useTranslations('frameworks');
  const [confirm, setConfirm] = useState(false);
  const severity = (criterion.severity in SEVERITY_BADGES ? criterion.severity : 'major') as keyof typeof SEVERITY_BADGES;

  const handleDelete = async () => {
    await domainFrameworksApi.deleteCriterion(frameworkId, criterion.id);
    onDelete();
  };

  return (
    <div className="flex items-start gap-3 py-2.5 border-b last:border-b-0 border-border">
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 flex-wrap">
          <p className="text-sm font-medium text-text">{criterion.label}</p>
          <span className={`badge ${SEVERITY_BADGES[severity]}`}>{t(`severity.${severity}`)}</span>
        </div>
        {criterion.description && (
          <p className="text-xs mt-0.5 leading-relaxed text-text-muted">
            {criterion.description}
          </p>
        )}
      </div>
      <div className="flex items-center gap-1 flex-shrink-0 mt-0.5">
        {confirm ? (
          <>
            <button onClick={handleDelete} className="text-xs px-2 py-1 rounded font-medium bg-danger/10 text-danger border border-danger/30">
              {t('delete')}
            </button>
            <button onClick={() => setConfirm(false)} className="text-xs px-2 py-1 rounded text-text-muted">{t('cancel')}</button>
          </>
        ) : (
          <button onClick={() => setConfirm(true)} className="p-1.5 rounded hover:bg-surface-hover transition-colors">
            <TrashIcon className="w-3.5 h-3.5 text-danger" />
          </button>
        )}
      </div>
    </div>
  );
}

// ── Add Criterion Form ────────────────────────────────────────────────────

function AddCriterionForm({
  frameworkId,
  onAdded,
  onCancel,
}: {
  frameworkId: string;
  onAdded: () => void;
  onCancel: () => void;
}) {
  const t = useTranslations('frameworks');
  const [label, setLabel] = useState('');
  const [description, setDescription] = useState('');
  const [severity, setSeverity] = useState<'major' | 'minor' | 'informational'>('major');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!label.trim()) { setError(t('labelRequired')); return; }
    setSaving(true);
    try {
      await domainFrameworksApi.addCriterion(frameworkId, {
        label: label.trim(),
        description: description.trim() || undefined,
        severity,
      });
      onAdded();
    } catch { setError(t('addFailed')); }
    finally { setSaving(false); }
  };

  return (
    <form onSubmit={handleSubmit} className="mt-3 p-3 rounded-md border space-y-3 animate-fade-in bg-surface-sunken border-border">
      <div className="flex gap-2">
        <input
          type="text"
          value={label}
          onChange={(e) => setLabel(e.target.value)}
          placeholder={t('labelPlaceholder')}
          className="flex-1 text-sm rounded-md px-3 py-2 focus:outline-none bg-surface-sunken text-text border border-border"
          required
          autoFocus
        />
        <select
          value={severity}
          onChange={(e) => setSeverity(e.target.value as 'major' | 'minor' | 'informational')}
          className="text-xs rounded-md px-2 py-2 focus:outline-none bg-surface-sunken text-text border border-border"
        >
          <option value="major">{t('severity.major')}</option>
          <option value="minor">{t('severity.minor')}</option>
          <option value="informational">{t('severity.informational')}</option>
        </select>
      </div>
      <textarea
        value={description}
        onChange={(e) => setDescription(e.target.value)}
        placeholder={t('descriptionPlaceholder')}
        rows={2}
        className="w-full text-xs rounded-md px-3 py-2 resize-none focus:outline-none bg-surface-sunken text-text border border-border"
      />
      {error && <p className="text-xs text-danger">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" disabled={saving} className="btn-primary text-xs py-1.5 px-3">
          {saving ? t('adding') : t('addCriterion')}
        </button>
        <button type="button" onClick={onCancel} className="btn-secondary text-xs py-1.5 px-3">{t('cancel')}</button>
      </div>
    </form>
  );
}

// ── Framework Card ────────────────────────────────────────────────────────

function FrameworkCard({
  framework,
  onDelete,
}: {
  framework: FrameworkRead;
  onDelete: () => void;
}) {
  const t = useTranslations('frameworks');
  const [isExpanded, setIsExpanded] = useState(false);
  const [showAddCriterion, setShowAddCriterion] = useState(false);
  const [deleteConfirm, setDeleteConfirm] = useState(false);
  const [localCriteria, setLocalCriteria] = useState(framework.criteria);

  const handleExport = async () => {
    try {
      const { data } = await domainFrameworksApi.exportFramework(framework.id);
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${framework.name.replace(/\s+/g, '_')}_framework.json`;
      a.click();
      URL.revokeObjectURL(url);
    } catch { /* silent */ }
  };

  const handleDelete = async () => {
    await domainFrameworksApi.delete(framework.id);
    onDelete();
  };

  return (
    <div className="rounded-md border overflow-hidden bg-surface-sunken border-border">
      {/* Header */}
      <div
        className="flex items-center gap-3 px-4 py-3 cursor-pointer hover:bg-surface-hover transition-colors"
        onClick={() => setIsExpanded((o) => !o)}
      >
        <div className="w-8 h-8 rounded-md flex items-center justify-center flex-shrink-0 bg-brand/10 border border-brand/30">
          <BeakerIcon className="w-4 h-4 text-brand" />
        </div>
        <div className="flex-1 min-w-0">
          <p className="text-sm font-semibold text-text">{framework.name}</p>
          <div className="flex items-center gap-2 mt-0.5">
            {framework.reference_standard && (
              <span className="text-xs px-1.5 py-0.5 rounded bg-border text-text-muted">
                {framework.reference_standard}
              </span>
            )}
            <span className="text-xs text-text-muted">
              {t('criteria', { count: localCriteria.length })}
            </span>
          </div>
        </div>
        <div className="flex items-center gap-1 flex-shrink-0" onClick={(e) => e.stopPropagation()}>
          <button onClick={handleExport} title={t('export')}
            className="p-1.5 rounded hover:bg-surface-hover transition-colors">
            <ArrowDownTrayIcon className="w-3.5 h-3.5 text-text-muted" />
          </button>
          {deleteConfirm ? (
            <>
              <button onClick={handleDelete}
                className="text-xs px-2 py-1 rounded font-medium bg-danger/10 text-danger border border-danger/30">
                {t('delete')}
              </button>
              <button onClick={() => setDeleteConfirm(false)}
                className="text-xs px-2 py-1 rounded text-text-muted">
                {t('cancel')}
              </button>
            </>
          ) : (
            <button onClick={() => setDeleteConfirm(true)} title={t('deleteFramework')}
              className="p-1.5 rounded hover:bg-surface-hover transition-colors">
              <TrashIcon className="w-3.5 h-3.5 text-danger" />
            </button>
          )}
        </div>
        {isExpanded
          ? <ChevronUpIcon className="w-4 h-4 flex-shrink-0 ml-1 text-text-muted" />
          : <ChevronDownIcon className="w-4 h-4 flex-shrink-0 ml-1 text-text-muted" />}
      </div>

      {/* Body */}
      {isExpanded && (
        <div className="px-4 pb-4 border-t border-border">
          {framework.description && (
            <p className="text-xs leading-relaxed mt-3 mb-3 text-text-muted">
              {framework.description}
            </p>
          )}

          {/* Criteria list */}
          <div className="mt-3">
            {localCriteria.length === 0 ? (
              <p className="text-xs text-center py-3 text-text-subtle">
                {t('noCriteria')}
              </p>
            ) : (
              localCriteria.map((c) => (
                <CriterionRow
                  key={c.id}
                  criterion={c}
                  frameworkId={framework.id}
                  onDelete={() => setLocalCriteria((prev) => prev.filter((x) => x.id !== c.id))}
                />
              ))
            )}
          </div>

          {/* Add criterion form */}
          {showAddCriterion ? (
            <AddCriterionForm
              frameworkId={framework.id}
              onAdded={async () => {
                setShowAddCriterion(false);
                // Reload criteria
                const { data } = await domainFrameworksApi.get(framework.id);
                setLocalCriteria(data.criteria);
              }}
              onCancel={() => setShowAddCriterion(false)}
            />
          ) : (
            <button
              onClick={() => setShowAddCriterion(true)}
              className="mt-3 flex items-center gap-1.5 text-xs font-medium transition-colors hover:opacity-80 text-brand"
            >
              <PlusIcon className="w-3.5 h-3.5" /> {t('addCriterion')}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

// ── New Framework Form ────────────────────────────────────────────────────

function NewFrameworkForm({
  onCreated,
  onCancel,
}: {
  onCreated: () => void;
  onCancel: () => void;
}) {
  const t = useTranslations('frameworks');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [reference, setReference] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) { setError(t('nameRequired')); return; }
    setSaving(true);
    try {
      await domainFrameworksApi.create({
        name: name.trim(),
        description: description.trim() || undefined,
        reference_standard: reference.trim() || undefined,
      });
      onCreated();
    } catch { setError(t('createFailed')); }
    finally { setSaving(false); }
  };

  return (
    <div className="card p-5 animate-fade-in">
      <h3 className="font-semibold text-text mb-4">{t('newTitle')}</h3>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label className="block text-xs font-medium mb-1.5 text-text-subtle">{t('name')}</label>
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t('namePlaceholder')}
            className="input-base"
            required autoFocus
          />
        </div>
        <div>
          <label className="block text-xs font-medium mb-1.5 text-text-subtle">{t('reference')}</label>
          <input
            type="text"
            value={reference}
            onChange={(e) => setReference(e.target.value)}
            placeholder={t('referencePlaceholder')}
            className="input-base"
          />
        </div>
        <div>
          <label className="block text-xs font-medium mb-1.5 text-text-subtle">{t('description')}</label>
          <textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder={t('descriptionFieldPlaceholder')}
            className="input-base min-h-[80px] resize-y"
            rows={3}
          />
        </div>
        {error && <p className="text-sm text-danger">{error}</p>}
        <div className="flex gap-3">
          <button type="submit" disabled={saving} className="btn-primary text-sm">
            {saving ? t('creating') : t('create')}
          </button>
          <button type="button" onClick={onCancel} className="btn-secondary text-sm">{t('cancel')}</button>
        </div>
      </form>
    </div>
  );
}

// ── Import Form ───────────────────────────────────────────────────────────

function ImportForm({ onImported, onCancel }: { onImported: () => void; onCancel: () => void }) {
  const t = useTranslations('frameworks');
  const [json, setJson] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  const handleImport = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    let parsed;
    try { parsed = JSON.parse(json); } catch { setError(t('invalidJson')); return; }
    if (!parsed.name) { setError(t('needsName')); return; }
    setSaving(true);
    try {
      await domainFrameworksApi.importFramework(parsed);
      onImported();
    } catch { setError(t('importFailed')); }
    finally { setSaving(false); }
  };

  return (
    <div className="card p-5 animate-fade-in">
      <h3 className="font-semibold text-text mb-4">{t('importTitle')}</h3>
      <form onSubmit={handleImport} className="space-y-4">
        <textarea
          value={json}
          onChange={(e) => setJson(e.target.value)}
          placeholder='{"name":"LCA","criteria":[{"label":"Functional unit defined","severity":"major"}]}'
          className="input-base font-mono text-xs min-h-[120px] resize-y"
          rows={5}
        />
        {error && <p className="text-xs text-danger">{error}</p>}
        <div className="flex gap-3">
          <button type="submit" disabled={saving} className="btn-primary text-sm">
            {saving ? t('importing') : t('import')}
          </button>
          <button type="button" onClick={onCancel} className="btn-secondary text-sm">{t('cancel')}</button>
        </div>
      </form>
    </div>
  );
}

// ── Main Page ─────────────────────────────────────────────────────────────

export default function DomainFrameworksPage() {
  const t = useTranslations('frameworks');
  const [frameworks, setFrameworks] = useState<FrameworkRead[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [showNewForm, setShowNewForm] = useState(false);
  const [showImport, setShowImport] = useState(false);

  const loadFrameworks = useCallback(async () => {
    try {
      const { data } = await domainFrameworksApi.list();
      setFrameworks(data);
    } catch { /* silent */ }
    finally { setIsLoading(false); }
  }, []);

  useEffect(() => { loadFrameworks(); }, [loadFrameworks]);

  return (
    <div className="page-narrow">
      <PageHeader
        className="mb-8"
        eyebrow={t('eyebrow')}
        title={t('title')}
        description={t('pageDescription')}
        actions={
          !showNewForm && !showImport && (
            <>
              <button
                onClick={() => setShowImport(true)}
                className="btn-secondary flex items-center gap-1.5 text-sm"
              >
                <ArrowUpTrayIcon className="w-4 h-4" aria-hidden /> {t('import')}
              </button>
              <button
                onClick={() => setShowNewForm(true)}
                className="btn-primary flex items-center gap-1.5 text-sm"
              >
                <PlusIcon className="w-4 h-4" aria-hidden /> {t('new')}
              </button>
            </>
          )
        }
      />

      {showNewForm && (
        <div className="mb-6">
          <NewFrameworkForm
            onCreated={async () => { setShowNewForm(false); await loadFrameworks(); }}
            onCancel={() => setShowNewForm(false)}
          />
        </div>
      )}

      {showImport && (
        <div className="mb-6">
          <ImportForm
            onImported={async () => { setShowImport(false); await loadFrameworks(); }}
            onCancel={() => setShowImport(false)}
          />
        </div>
      )}

      {isLoading ? (
        <div className="space-y-3">
          {[1, 2].map((i) => <div key={i} className="skeleton h-16 rounded-md" />)}
        </div>
      ) : frameworks.length === 0 && !showNewForm ? (
        <div className="card p-12 text-center">
          <BeakerIcon className="w-12 h-12 mx-auto mb-4 text-text-subtle" />
          <p className="font-medium text-text mb-2">{t('empty')}</p>
          <p className="text-sm mb-6 text-text-muted">{t('emptyHelp')}</p>
          <button onClick={() => setShowNewForm(true)} className="btn-primary text-sm inline-flex items-center gap-2">
            <PlusIcon className="w-4 h-4" /> {t('createFirst')}
          </button>
        </div>
      ) : (
        <div className="space-y-3">
          {frameworks.map((fw) => (
            <FrameworkCard
              key={fw.id}
              framework={fw}
              onDelete={() => setFrameworks((prev) => prev.filter((f) => f.id !== fw.id))}
            />
          ))}
        </div>
      )}
    </div>
  );
}
