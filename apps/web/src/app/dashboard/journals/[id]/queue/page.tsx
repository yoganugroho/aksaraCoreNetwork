'use client';

/**
 * The editorial queue (SPEC-editorial-workflow R5): the journal's manuscripts
 * in five groups. Associate editors start on their own ("mine"); the API
 * shows them only what they handle anyway.
 */
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useParams } from 'next/navigation';
import PageHeader from '@/components/PageHeader';
import { useAuth } from '@/contexts/AuthContext';
import { apiErrorMessage, journalMembersApi, type StaffMember } from '@/lib/api';
import { type Queue, editorCandidates, mineByDefault, queueSections } from '@/lib/workflow';
import { useDates, useStaffStateLabel } from '@/i18n/hooks';
import { workflowApi } from '@/lib/workflow-api';

type Filter = { kind: 'mine' } | { kind: 'all' } | { kind: 'editor'; id: string };

export default function QueuePage() {
  const { day: date } = useDates();
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const t = useTranslations('editorial');
  const tc = useTranslations('common');
  const staffStateLabel = useStaffStateLabel();
  const [filter, setFilter] = useState<Filter | null>(null);
  const [queue, setQueue] = useState<Queue | null>(null);
  const [staff, setStaff] = useState<StaffMember[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (user && !filter) setFilter({ kind: mineByDefault(user, id) ? 'mine' : 'all' });
  }, [user, id, filter]);

  useEffect(() => {
    journalMembersApi.list(id).then((r) => setStaff(r.data)).catch(() => setStaff([]));
  }, [id]);

  useEffect(() => {
    if (!filter) return;
    let cancelled = false;
    const params = filter.kind === 'editor' ? { editor_id: filter.id, mine: false } : { mine: filter.kind === 'mine' };
    workflowApi.queue(id, params)
      .then((r) => { if (!cancelled) { setQueue(r.data); setError(null); } })
      .catch((err) => {
        if (!cancelled) setError(apiErrorMessage(err, t('queue.loadFailed'), t('queue.forbidden')));
      });
    return () => { cancelled = true; };
  }, [id, filter, t]);

  const editors = editorCandidates(staff, []);
  const value = !filter ? '' : filter.kind === 'editor' ? filter.id : filter.kind;

  return (
    <div className="page">
      <PageHeader eyebrow={t('journal')} title={t('queue.title')} />

      <div className="mb-6 flex flex-wrap items-center gap-3">
        <label htmlFor="queue-filter" className="text-sm text-text-muted">{t('queue.show')}</label>
        <select id="queue-filter" className="input-base" value={value}
          onChange={(e) => {
            const v = e.target.value;
            setFilter(v === 'mine' || v === 'all' ? { kind: v } : { kind: 'editor', id: v });
          }}>
          <option value="mine">{t('queue.mine')}</option>
          <option value="all">{t('queue.all')}</option>
          {editors.length > 0 && (
            <optgroup label={t('queue.byEditor')}>
              {editors.map((e) => <option key={e.user_id} value={e.user_id}>{e.full_name}</option>)}
            </optgroup>
          )}
        </select>
      </div>

      {error && <p role="alert" className="notice notice-danger">{error}</p>}
      {!queue && !error && <p aria-busy="true" className="text-text-muted">{tc('loading')}</p>}

      {queue && (
        <div className="space-y-8">
          {queueSections(queue).map((section) => (
            <section key={section.key} aria-labelledby={`q-${section.key}`}>
              <h2 id={`q-${section.key}`} className="mb-2 font-display text-lg font-semibold">
                {t(`queue.groups.${section.key}.label`)} <span className="text-sm font-normal text-text-muted">({section.rows.length})</span>
              </h2>
              {section.rows.length === 0 ? (
                <p className="text-sm text-text-muted">{t(`queue.groups.${section.key}.empty`)}</p>
              ) : (
                <div className="card overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="text-left text-text-muted">
                        <th className="p-3 font-medium">{t('columns.number')}</th>
                        <th className="p-3 font-medium">{t('columns.title')}</th>
                        <th className="p-3 font-medium">{t('columns.state')}</th>
                        <th className="p-3 font-medium">{t('columns.leadEditor')}</th>
                        <th className="p-3 font-medium">{t('columns.lastChange')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {section.rows.map((r) => (
                        <tr key={r.id} className="border-t border-border">
                          <td className="p-3 font-mono whitespace-nowrap">{r.display_number ?? '—'}</td>
                          <td className="p-3">
                            <Link className="hover:underline"
                              href={section.key === 'desk_review'
                                ? `/dashboard/manuscripts/${r.id}/desk`
                                : `/dashboard/journals/${id}/submissions/${r.id}`}>
                              {r.title || t('untitled')}
                            </Link>
                          </td>
                          <td className="p-3 whitespace-nowrap">{staffStateLabel(r.editorial_state)}</td>
                          <td className="p-3">{r.lead_editor_name ?? <span className="text-text-muted">{t('none')}</span>}</td>
                          <td className="p-3 whitespace-nowrap">{date(r.updated_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
