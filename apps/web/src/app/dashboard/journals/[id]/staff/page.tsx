'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useTranslations } from 'next-intl';
import PageHeader from '@/components/PageHeader';
import { ArrowLeftIcon, TrashIcon, UserPlusIcon } from '@heroicons/react/24/outline';
import {
  apiErrorMessage,
  isSuperAdmin,
  journalMembersApi,
  journalsApi,
  JournalRead,
  JournalRole,
  StaffMember,
} from '@/lib/api';
import { canManageRole, grantableRoles, journalRoles } from '@/lib/journalAccess';
import { useAuth } from '@/contexts/AuthContext';

type LoadState = 'loading' | 'ready' | 'forbidden' | 'not-found' | 'error';

export default function JournalStaffPage() {
  const { id } = useParams<{ id: string }>();
  const { user, refresh } = useAuth();
  const t = useTranslations('staff');
  const tr = useTranslations('roles');
  const roleLabel = (r: string) => (tr.has(r) ? tr(r) : r);
  const isAdmin = isSuperAdmin(user);
  const myRoles = journalRoles(user, id);
  const addableRoles = grantableRoles(myRoles, isAdmin);

  const [journal, setJournal] = useState<JournalRead | null>(null);
  const [staff, setStaff] = useState<StaffMember[]>([]);
  const [loadState, setLoadState] = useState<LoadState>('loading');
  const [loadError, setLoadError] = useState('');

  const [email, setEmail] = useState('');
  const [role, setRole] = useState<JournalRole | ''>('');
  const [addError, setAddError] = useState('');
  const [isAdding, setIsAdding] = useState(false);

  const [removeConfirm, setRemoveConfirm] = useState<string | null>(null);
  const [removeError, setRemoveError] = useState('');

  const loadStaff = useCallback(async () => {
    try {
      const [journalRes, staffRes] = await Promise.all([
        journalsApi.get(id),
        journalMembersApi.list(id),
      ]);
      setJournal(journalRes.data);
      setStaff(staffRes.data);
      setLoadState('ready');
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 403) setLoadState('forbidden');
      else if (status === 404 || status === 422) setLoadState('not-found');
      else {
        setLoadError(apiErrorMessage(err, t('loadFailed')));
        setLoadState('error');
      }
    }
  }, [id, t]);

  useEffect(() => { loadStaff(); }, [loadStaff]);

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    setAddError('');
    const selectedRole = role || addableRoles[0];
    if (!email.trim() || !selectedRole) return;

    setIsAdding(true);
    try {
      await journalMembersApi.add(id, { email: email.trim(), role: selectedRole });
      setEmail('');
      await Promise.all([loadStaff(), refresh()]);
    } catch (err) {
      setAddError(apiErrorMessage(err, t('addFailed'), t('forbiddenChange')));
    } finally {
      setIsAdding(false);
    }
  };

  const handleRemove = async (membershipId: string) => {
    setRemoveError('');
    try {
      await journalMembersApi.remove(id, membershipId);
      setRemoveConfirm(null);
      await Promise.all([loadStaff(), refresh()]);
    } catch (err) {
      setRemoveConfirm(null);
      setRemoveError(apiErrorMessage(err, t('removeFailed'), t('forbiddenChange')));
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
        {[1, 2].map((i) => (
          <div key={i} className="card p-5"><div className="skeleton h-10 w-full rounded" /></div>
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

  return (
    <div className="page">
      {backLink}
      <PageHeader
        className="mt-4 mb-6"
        eyebrow={journal?.name}
        title={t('title')}
        description={t('description')}
      />

      {addableRoles.length > 0 && (
        <div className="card p-6 mb-6">
          <h2 className="font-semibold text-text mb-4">{t('add')}</h2>
          <form onSubmit={handleAdd} className="flex flex-col sm:flex-row gap-3">
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder={t('emailPlaceholder')}
              className="input-base flex-1"
              aria-label={t('email')}
              required
            />
            <select
              value={role || addableRoles[0]}
              onChange={(e) => setRole(e.target.value as JournalRole)}
              className="input-base sm:w-56"
              aria-label={t('role')}
            >
              {addableRoles.map((r) => (
                <option key={r} value={r}>{roleLabel(r)}</option>
              ))}
            </select>
            <button type="submit" disabled={isAdding} className="btn-primary text-sm inline-flex items-center gap-2">
              <UserPlusIcon className="w-4 h-4" />
              {isAdding ? t('adding') : t('addButton')}
            </button>
          </form>
          {addError && <p role="alert" className="text-sm text-danger mt-3">{addError}</p>}
        </div>
      )}

      {removeError && <p role="alert" className="text-sm text-danger mb-4">{removeError}</p>}

      {staff.length === 0 ? (
        <div className="card p-12 text-center">
          <p className="text-sm text-text-subtle">{t('empty')}</p>
        </div>
      ) : (
        <div className="card overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs uppercase tracking-wider text-text-muted">
                <th className="px-5 py-3 font-bold">{t('name')}</th>
                <th className="px-5 py-3 font-bold">{t('email')}</th>
                <th className="px-5 py-3 font-bold">{t('role')}</th>
                <th className="px-5 py-3" />
              </tr>
            </thead>
            <tbody>
              {staff.map((m) => (
                <tr key={m.id} className="border-t border-border-subtle">
                  <td className="px-5 py-3 text-text">
                    {m.user.full_name}
                    {m.user.affiliation && (
                      <span className="block text-xs text-text-subtle">{m.user.affiliation}</span>
                    )}
                  </td>
                  <td className="px-5 py-3 text-text-muted">{m.user.email}</td>
                  <td className="px-5 py-3">
                    <span className="text-xs px-2 py-1 rounded border border-border text-text-muted whitespace-nowrap">
                      {roleLabel(m.role)}
                    </span>
                  </td>
                  <td className="px-5 py-3 text-right whitespace-nowrap">
                    {canManageRole(myRoles, m.role, isAdmin) &&
                      (removeConfirm === m.id ? (
                        <span className="inline-flex gap-2">
                          <button onClick={() => handleRemove(m.id)} className="btn-danger text-xs px-3 py-2">
                            {t('remove')}
                          </button>
                          <button onClick={() => setRemoveConfirm(null)} className="btn-ghost text-xs px-3 py-2">
                            {t('cancel')}
                          </button>
                        </span>
                      ) : (
                        <button
                          onClick={() => setRemoveConfirm(m.id)}
                          className="btn-ghost text-xs px-2 py-2"
                          title={t('removeAs', { name: m.user.full_name, role: roleLabel(m.role) })}
                        >
                          <TrashIcon className="w-4 h-4 text-danger hover:text-text transition-colors" />
                        </button>
                      ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
