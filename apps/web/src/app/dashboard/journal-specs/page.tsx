'use client';

import PageHeader from '@/components/PageHeader';
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { apiErrorMessage, isSuperAdmin, journalsApi, JournalRead } from '@/lib/api';
import { canEditJournal, canViewActivity, canViewAILedger, canViewStaff } from '@/lib/journalAccess';
import { useAuth } from '@/contexts/AuthContext';
import { PlusIcon, TrashIcon, PencilIcon, BookOpenIcon, CircleStackIcon, UsersIcon, ClockIcon, Cog6ToothIcon, CpuChipIcon } from '@heroicons/react/24/outline';
import KnowledgeBaseUploader from '@/components/KnowledgeBaseUploader';

// Journal review guidelines feed every reviewer's AI prompts, so the API
// lets only platform admins create or delete journals, and only admins or
// that journal's managers edit one (journalSpecs.forbidden).

export default function JournalSpecsPage() {
  const { user } = useAuth();
  const t = useTranslations('journalSpecs');
  const isAdmin = isSuperAdmin(user);
  const [activeTab, setActiveTab] = useState<'journals' | 'kb'>('journals');
  const [journals, setJournals] = useState<JournalRead[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [deleteConfirm, setDeleteConfirm] = useState<string | null>(null);

  const [form, setForm] = useState({
    name: '',
    scope: '',
    review_guidelines: '',
    manager_email: '',
  });
  const [formError, setFormError] = useState('');
  const [deleteError, setDeleteError] = useState('');
  const [isSaving, setIsSaving] = useState(false);

  const loadJournals = useCallback(async () => {
    try {
      const { data } = await journalsApi.list();
      setJournals(data);
    } catch (err) {
      console.error(err);
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => { loadJournals(); }, [loadJournals]);

  const handleEdit = (journal: JournalRead) => {
    setForm({
      name: journal.name,
      scope: journal.scope || '',
      review_guidelines: journal.review_guidelines || '',
      manager_email: '',
    });
    setEditingId(journal.id);
    setShowForm(true);
    setFormError('');
  };

  const handleAddNew = () => {
    setForm({ name: '', scope: '', review_guidelines: '', manager_email: '' });
    setEditingId(null);
    setShowForm(true);
    setFormError('');
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError('');
    if (!form.name.trim()) {
      setFormError(t('nameRequired'));
      return;
    }

    setIsSaving(true);
    try {
      if (editingId) {
        await journalsApi.update(editingId, {
          name: form.name,
          scope: form.scope || undefined,
          review_guidelines: form.review_guidelines || undefined,
        });
      } else {
        await journalsApi.create({
          name: form.name,
          scope: form.scope || undefined,
          review_guidelines: form.review_guidelines || undefined,
          manager_email: form.manager_email.trim() || undefined,
        });
      }
      setShowForm(false);
      await loadJournals();
    } catch (err: unknown) {
      setFormError(apiErrorMessage(err, t('saveFailed'), t('forbidden')));
    } finally {
      setIsSaving(false);
    }
  };

  const handleDelete = async (id: string) => {
    setDeleteError('');
    try {
      await journalsApi.delete(id);
      setDeleteConfirm(null);
      setJournals((prev) => prev.filter((j) => j.id !== id));
    } catch (err) {
      setDeleteConfirm(null);
      setDeleteError(apiErrorMessage(err, t('deleteFailed'), t('forbidden')));
    }
  };

  return (
    <div className="page">
      <PageHeader
        eyebrow={t('eyebrow')}
        title={t('title')}
        description={t('description')}
        actions={
          activeTab === 'journals' && !showForm && isAdmin && (
            <button onClick={handleAddNew} className="btn-primary flex items-center gap-2 text-sm">
              <PlusIcon className="w-4 h-4" aria-hidden />
              {t('add')}
            </button>
          )
        }
      />

      {/* Tabs */}
      <div className="flex gap-1 mb-6 p-1 rounded-md bg-surface-sunken">
        <button
          onClick={() => setActiveTab('journals')}
          aria-pressed={activeTab === 'journals'}
          className={`flex items-center gap-2 text-sm px-4 py-2 rounded-md font-medium border transition-colors cursor-pointer ${
            activeTab === 'journals' ? 'bg-surface border-border text-text' : 'border-transparent text-text-muted hover:text-text'
          }`}
        >
          <BookOpenIcon className="w-4 h-4" /> {t('profiles')}
        </button>
        <button
          onClick={() => setActiveTab('kb')}
          aria-pressed={activeTab === 'kb'}
          className={`flex items-center gap-2 text-sm px-4 py-2 rounded-md font-medium border transition-colors cursor-pointer ${
            activeTab === 'kb' ? 'bg-surface border-border text-text' : 'border-transparent text-text-muted hover:text-text'
          }`}
        >
          <CircleStackIcon className="w-4 h-4" /> {t('kb')}
        </button>
      </div>

      {activeTab === 'journals' && !isAdmin && (
        <p className="text-sm mb-6 text-text-subtle">{t('notAdmin')}</p>
      )}

      {activeTab === 'journals' && deleteError && (
        <p role="alert" className="text-sm text-danger mb-6">{deleteError}</p>
      )}

      {showForm && (editingId ? canEditJournal(user, editingId) : isAdmin) && (
        <div className="card p-6 mb-6 animate-fade-in">
          <h2 className="font-semibold text-text mb-4">
            {editingId ? t('edit') : t('add')}
          </h2>
          <form onSubmit={handleSave} className="space-y-4">
            <div>
              <label className="block text-sm font-medium mb-2 text-text-subtle">
                {t('name')}
              </label>
              <input
                type="text"
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                placeholder={t('namePlaceholder')}
                className="input-base"
                required
              />
            </div>

            <div>
              <label className="block text-sm font-medium mb-2 text-text-subtle">
                {t('scope')}
              </label>
              <textarea
                value={form.scope}
                onChange={(e) => setForm((f) => ({ ...f, scope: e.target.value }))}
                placeholder={t('scopePlaceholder')}
                className="input-base min-h-[100px] resize-y"
              />
            </div>

            <div>
              <label className="block text-sm font-medium mb-2 text-text-subtle">
                {t('guidelines')}
              </label>
              <textarea
                value={form.review_guidelines}
                onChange={(e) => setForm((f) => ({ ...f, review_guidelines: e.target.value }))}
                placeholder={t('guidelinesPlaceholder')}
                className="input-base min-h-[150px] resize-y"
              />
            </div>

            {!editingId && (
              <div>
                <label className="block text-sm font-medium mb-2 text-text-subtle">
                  {t('manager')}
                </label>
                <input
                  type="email"
                  value={form.manager_email}
                  onChange={(e) => setForm((f) => ({ ...f, manager_email: e.target.value }))}
                  placeholder="manager@example.org"
                  className="input-base"
                />
                <p className="text-xs mt-1 text-text-muted">{t('managerHelp')}</p>
              </div>
            )}

            {formError && (
              <p role="alert" className="text-sm text-danger">{formError}</p>
            )}

            <div className="flex gap-3 pt-2">
              <button type="submit" disabled={isSaving} className="btn-primary text-sm">
                {isSaving ? t('saving') : t('save')}
              </button>
              <button type="button" onClick={() => setShowForm(false)} className="btn-secondary text-sm">
                {t('cancel')}
              </button>
            </div>
          </form>
        </div>
      )}

      {activeTab === 'kb' ? (
        <KnowledgeBaseUploader />
      ) : isLoading ? (
        <div className="space-y-3">
          {[1, 2].map((i) => (
            <div key={i} className="card p-5"><div className="skeleton h-10 w-full rounded" /></div>
          ))}
        </div>
      ) : journals.length === 0 && !showForm ? (
        <div className="card p-12 text-center">
          <BookOpenIcon className="w-12 h-12 mx-auto mb-4 text-text-subtle" />
          <p className="font-medium text-text mb-1">{t('empty')}</p>
          <p className="text-sm text-text-subtle mb-4">
            {isAdmin ? t('emptyAdmin') : t('emptyOther')}
          </p>
          {isAdmin && (
            <button onClick={handleAddNew} className="btn-primary text-sm inline-flex items-center gap-2">
              <PlusIcon className="w-4 h-4" /> {t('addFirst')}
            </button>
          )}
        </div>
      ) : (
        <div className="space-y-4">
          {journals.map((journal) => (
            <div key={journal.id} className="card p-5">
              <div className="flex items-start justify-between">
                <div>
                  <h3 className="font-semibold text-lg text-text">{journal.name}</h3>
                  
                  {journal.scope && (
                    <div className="mt-3">
                      <h4 className="text-xs font-bold text-text-muted mb-1">{t('scopeHeading')}</h4>
                      <p className="text-sm text-text-subtle whitespace-pre-wrap">{journal.scope}</p>
                    </div>
                  )}

                  {journal.review_guidelines && (
                    <div className="mt-3">
                      <h4 className="text-xs font-bold text-text-muted mb-1">{t('guidelinesHeading')}</h4>
                      <p className="text-sm text-text-subtle whitespace-pre-wrap">{journal.review_guidelines}</p>
                    </div>
                  )}
                </div>

                {(canViewStaff(user, journal.id) || canEditJournal(user, journal.id)) && (
                  <div className="flex items-center gap-2 ml-4 flex-shrink-0">
                    {canViewStaff(user, journal.id) && (
                      <Link
                        href={`/dashboard/journals/${journal.id}/staff`}
                        className="btn-ghost text-xs px-2 py-2"
                        title={t('staff')}
                      >
                        <UsersIcon className="w-4 h-4 text-text-subtle hover:text-text transition-colors" />
                      </Link>
                    )}

                    {canViewStaff(user, journal.id) && (
                      <Link
                        href={`/dashboard/journals/${journal.id}/settings`}
                        className="btn-ghost text-xs px-2 py-2"
                        title={t('settings')}
                      >
                        <Cog6ToothIcon className="w-4 h-4 text-text-subtle hover:text-text transition-colors" />
                      </Link>
                    )}

                    {canViewActivity(user, journal.id) && (
                      <Link
                        href={`/dashboard/journals/${journal.id}/activity`}
                        className="btn-ghost text-xs px-2 py-2"
                        title={t('activity')}
                      >
                        <ClockIcon className="w-4 h-4 text-text-subtle hover:text-text transition-colors" />
                      </Link>
                    )}

                    {canViewAILedger(user, journal.id) && (
                      <Link
                        href={`/dashboard/journals/${journal.id}/ai`}
                        className="btn-ghost text-xs px-2 py-2"
                        title={t('ai')}
                      >
                        <CpuChipIcon className="w-4 h-4 text-text-subtle hover:text-text transition-colors" />
                      </Link>
                    )}

                    {canEditJournal(user, journal.id) && (
                      <button
                        onClick={() => handleEdit(journal)}
                        className="btn-ghost text-xs px-2 py-2"
                        title={t('edit')}
                      >
                        <PencilIcon className="w-4 h-4 text-text-subtle hover:text-text transition-colors" />
                      </button>
                    )}

                    {!isAdmin ? null : deleteConfirm === journal.id ? (
                      <div className="flex gap-2">
                        <button onClick={() => handleDelete(journal.id)} className="btn-danger text-xs px-3 py-2">
                          {t('confirm')}
                        </button>
                        <button onClick={() => setDeleteConfirm(null)} className="btn-ghost text-xs px-3 py-2">
                          {t('cancel')}
                        </button>
                      </div>
                    ) : (
                      <button
                        onClick={() => setDeleteConfirm(journal.id)}
                        className="btn-ghost text-xs px-2 py-2"
                        title={t('delete')}
                      >
                        <TrashIcon className="w-4 h-4 text-danger hover:text-text transition-colors" />
                      </button>
                    )}
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
