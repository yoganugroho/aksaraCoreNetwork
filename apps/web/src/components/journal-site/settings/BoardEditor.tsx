'use client';

/* eslint-disable @next/next/no-img-element -- API-served, already resized */
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { ArrowDownIcon, ArrowUpIcon, PencilIcon, PlusIcon, TrashIcon, UserGroupIcon } from '@heroicons/react/24/outline';
import { apiErrorMessage, journalSiteApi, type BoardMember, type SiteView } from '@/lib/api';
import { assetSrc } from '../links';
import MemberForm from './MemberForm';

/** The editorial board: add, edit, reorder (buttons, not drag), remove. */
export default function BoardEditor({
  journalId,
  board,
  canEdit,
  onChange,
}: {
  journalId: string;
  board: BoardMember[];
  canEdit: boolean;
  onChange: (view: SiteView) => void;
}) {
  const t = useTranslations('siteSettings');
  const [editing, setEditing] = useState<BoardMember | 'new' | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');

  const run = async (action: () => Promise<{ data: SiteView }>, done: string) => {
    setError('');
    try {
      const res = await action();
      onChange(res.data);
      setStatus(done);
    } catch (err) {
      setError(apiErrorMessage(err, t('board.saveFailed')));
    }
  };

  const move = (index: number, by: -1 | 1) => {
    const ids = board.map((m) => m.id);
    [ids[index], ids[index + by]] = [ids[index + by], ids[index]];
    run(() => journalSiteApi.reorder(journalId, ids), by < 0 ? t('movedUp', { name: board[index].name }) : t('movedDown', { name: board[index].name }));
  };

  return (
    <section aria-labelledby="board-title" className="card space-y-4 p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="board-title" className="font-semibold text-text">{t('board.title')}</h2>
          <p className="text-xs text-text-muted">{t('board.intro')}</p>
        </div>
        {canEdit && editing === null && board.length > 0 && (
          <button type="button" onClick={() => setEditing('new')} className="btn-secondary flex items-center gap-1.5 text-sm">
            <PlusIcon className="h-4 w-4" aria-hidden /> {t('board.add')}
          </button>
        )}
      </div>

      <p role="status" className="sr-only">{status}</p>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}

      {board.length === 0 && editing === null && (
        <div className="rounded-md border border-dashed border-border px-6 py-8 text-center">
          <UserGroupIcon className="mx-auto h-8 w-8 text-text-subtle" aria-hidden />
          <p className="mt-2 text-sm font-medium text-text">{t('board.empty')}</p>
          <p className="text-xs text-text-muted">{t('board.emptyHelp')}</p>
          {canEdit && (
            <button type="button" onClick={() => setEditing('new')} className="btn-primary mt-4 text-sm">
              {t('board.addFirst')}
            </button>
          )}
        </div>
      )}

      {board.length > 0 && (
        <ol className="divide-y divide-border-subtle">
          {board.map((m, i) =>
            editing !== 'new' && editing?.id === m.id ? (
              <li key={m.id} className="py-3">
                <MemberForm journalId={journalId} member={m} onCancel={() => setEditing(null)} onDone={(v) => { onChange(v); setEditing(null); setStatus(t('nameSaved', { name: m.name })); }} />
              </li>
            ) : (
              <li key={m.id} className="flex items-center gap-3 py-3">
                {m.photo ? (
                  <img src={assetSrc(m.photo.url)} width={m.photo.width} height={m.photo.height} alt="" className="h-10 w-10 flex-shrink-0 rounded-full object-cover" />
                ) : (
                  <span aria-hidden className="h-10 w-10 flex-shrink-0 rounded-full bg-surface-sunken" />
                )}
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium text-text">{m.name}</p>
                  <p className="truncate text-xs text-text-muted">{[m.title, m.affiliation].filter(Boolean).join(' · ') || '—'}</p>
                </div>
                {canEdit && (
                  <div className="flex flex-shrink-0 items-center gap-0.5">
                    <button type="button" onClick={() => move(i, -1)} disabled={i === 0} aria-label={t('moveUp', { name: m.name })} className="btn-ghost p-2 disabled:opacity-40">
                      <ArrowUpIcon className="h-4 w-4" aria-hidden />
                    </button>
                    <button type="button" onClick={() => move(i, 1)} disabled={i === board.length - 1} aria-label={t('moveDown', { name: m.name })} className="btn-ghost p-2 disabled:opacity-40">
                      <ArrowDownIcon className="h-4 w-4" aria-hidden />
                    </button>
                    <button type="button" onClick={() => setEditing(m)} aria-label={t('edit', { name: m.name })} className="btn-ghost p-2">
                      <PencilIcon className="h-4 w-4" aria-hidden />
                    </button>
                    {confirming === m.id ? (
                      <span className="ml-1 flex items-center gap-1">
                        <button type="button" onClick={() => { setConfirming(null); run(() => journalSiteApi.removeMember(journalId, m.id), t('nameRemoved', { name: m.name })); }} className="btn-danger px-2 py-1 text-xs">
                          {t('remove')}
                        </button>
                        <button type="button" onClick={() => setConfirming(null)} className="btn-ghost px-2 py-1 text-xs">{t('keep')}</button>
                      </span>
                    ) : (
                      <button type="button" onClick={() => setConfirming(m.id)} aria-label={t('removeName', { name: m.name })} className="btn-ghost p-2 text-danger">
                        <TrashIcon className="h-4 w-4" aria-hidden />
                      </button>
                    )}
                  </div>
                )}
              </li>
            ),
          )}
        </ol>
      )}

      {editing === 'new' && (
        <MemberForm journalId={journalId} member={null} onCancel={() => setEditing(null)} onDone={(v) => { onChange(v); setEditing(null); setStatus(t('board.added')); }} />
      )}
    </section>
  );
}
