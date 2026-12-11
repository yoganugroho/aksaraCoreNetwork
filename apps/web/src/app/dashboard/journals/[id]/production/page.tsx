'use client';

/**
 * The production queue (SPEC-production R5; task T6): every accepted
 * manuscript not yet scheduled, with whose turn it is and for how long,
 * longest waiting first. Associate editors see only the papers they handle.
 */
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useParams } from 'next/navigation';
import PageHeader from '@/components/PageHeader';
import { apiErrorMessage } from '@/lib/api';
import { type ProductionQueueRow, waitingDays } from '@/lib/production';
import { productionApi } from '@/lib/production-api';
import { useStaffStateLabel } from '@/i18n/hooks';

export default function ProductionQueuePage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations('editorial');
  const tc = useTranslations('common');
  const staffStateLabel = useStaffStateLabel();
  const [rows, setRows] = useState<ProductionQueueRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    productionApi.queue(id)
      .then((r) => setRows(r.data.items))
      .catch((err) => setError(apiErrorMessage(err, t('productionQueue.loadFailed'))));
  }, [id, t]);

  return (
    <div className="page">
      <PageHeader title={t('productionQueue.title')} description={t('productionQueue.description')} />

      {error && <p role="alert" className="notice notice-danger">{error}</p>}
      {!rows && !error && <p aria-busy="true" className="text-text-muted">{tc('loading')}</p>}
      {rows && rows.length === 0 && <p className="text-sm text-text-muted">{t('productionQueue.empty')}</p>}
      {rows && rows.length > 0 && (
        <div className="card overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-text-muted">
                <th className="p-3 font-medium">{t('columns.number')}</th>
                <th className="p-3 font-medium">{t('columns.title')}</th>
                <th className="p-3 font-medium">{t('columns.state')}</th>
                <th className="p-3 font-medium">{t('productionQueue.turnColumn')}</th>
                <th className="p-3 font-medium">{t('productionQueue.waitingColumn')}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const days = waitingDays(r.since);
                return (
                  <tr key={r.id} className="border-t border-border">
                    <td className="p-3 font-mono whitespace-nowrap">{r.display_number ?? '—'}</td>
                    <td className="p-3">
                      <Link className="hover:underline" href={`/dashboard/manuscripts/${r.id}/production`}>
                        {r.title || t('untitled')}
                      </Link>
                    </td>
                    <td className="p-3 whitespace-nowrap">{staffStateLabel(r.editorial_state)}</td>
                    <td className="p-3 whitespace-nowrap">
                      {r.turn === 'publishing' ? (
                        <Link className="link" href={`/dashboard/journals/${id}/issues`}>{t('productionQueue.schedule')}</Link>
                      ) : r.turn ? (t.has(`productionQueue.turn.${r.turn}`) ? t(`productionQueue.turn.${r.turn}`) : r.turn) : '—'}
                    </td>
                    <td className="p-3 whitespace-nowrap">
                      {days === null ? '—' : t('productionQueue.waiting', { days })}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
