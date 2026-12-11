'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { useConfirm } from '@/components/ConfirmDialog';
import { useAuth } from '@/contexts/AuthContext';
import { apiErrorMessage, authApi } from '@/lib/api';

/** Download my data, delete my account (SPEC-identity R5). */
export default function AccountDataCard() {
  const t = useTranslations('settings.account');
  const confirm = useConfirm();
  const router = useRouter();
  const { logout } = useAuth();
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState('');
  const [password, setPassword] = useState('');
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState('');

  const download = async () => {
    setExporting(true);
    setExportError('');
    try {
      const { data } = await authApi.exportMyData();
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }),
      );
      const a = document.createElement('a');
      a.href = url;
      a.download = 'aksara-my-data.json';
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setExportError(apiErrorMessage(err, t('exportFailed')));
    } finally {
      setExporting(false);
    }
  };

  const remove = async (e: React.FormEvent) => {
    e.preventDefault();
    const ok = await confirm({
      title: t('confirmTitle'),
      description: t('confirmText'),
      confirmLabel: t('delete'),
      danger: true,
    });
    if (!ok) return;
    setDeleting(true);
    setDeleteError('');
    try {
      await authApi.deleteAccount(password);
    } catch (err) {
      setDeleteError(apiErrorMessage(err, t('deleteFailed'), t('wrongPassword')));
      setDeleting(false);
      return;
    }
    // The API already cleared the cookies; this forgets the signed-in user.
    await logout().catch(() => {});
    router.push('/');
  };

  return (
    <section aria-labelledby="account-data-title" className="card mt-6 p-6">
      <h2 id="account-data-title" className="font-semibold text-text">{t('title')}</h2>

      <p className="mt-1 text-sm text-text-muted">{t('exportHelp')}</p>
      <button type="button" onClick={download} disabled={exporting} className="btn-secondary mt-3 text-sm">
        {exporting ? t('exporting') : t('export')}
      </button>
      {exportError && <p role="alert" className="mt-2 text-sm text-danger">{exportError}</p>}

      <form onSubmit={remove} className="mt-6 border-t border-border-subtle pt-6">
        <h3 className="font-medium text-text">{t('deleteTitle')}</h3>
        <p className="mt-1 text-sm text-text-muted">{t('deleteHelp')}</p>
        <label htmlFor="delete-password" className="label-base mt-4">{t('password')}</label>
        <input
          id="delete-password"
          type="password"
          autoComplete="current-password"
          className="input-base max-w-xs"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
        />
        <div className="mt-3">
          <button type="submit" disabled={deleting || !password} className="btn-danger text-sm">
            {deleting ? t('deleting') : t('delete')}
          </button>
        </div>
        {deleteError && <p role="alert" className="mt-2 text-sm text-danger">{deleteError}</p>}
      </form>
    </section>
  );
}
