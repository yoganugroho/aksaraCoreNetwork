'use client';

/* eslint-disable @next/next/no-img-element -- API-served, already resized */
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { ArrowDownIcon, ArrowUpIcon, GlobeAltIcon, PencilIcon, PlusIcon, TrashIcon } from '@heroicons/react/24/outline';
import { apiErrorMessage, journalSiteApi, type Indexer, type SiteView } from '@/lib/api';
import { assetSrc } from '../links';
import IndexerForm from './IndexerForm';

/** "Indexed in" badges: add, edit, reorder (buttons, not drag), remove. */
export default function IndexerEditor({
  journalId,
  indexers,
  canEdit,
  onChange,
}: {
  journalId: string;
  indexers: Indexer[];
  canEdit: boolean;
  onChange: (view: SiteView) => void;
}) {
  const t = useTranslations('siteSettings');
  const [editing, setEditing] = useState<Indexer | 'new' | null>(null);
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
      setError(apiErrorMessage(err, t('indexers.saveFailed')));
    }
  };

  const move = (index: number, by: -1 | 1) => {
    const ids = indexers.map((x) => x.id);
    [ids[index], ids[index + by]] = [ids[index + by], ids[index]];
    run(() => journalSiteApi.reorderIndexers(journalId, ids), by < 0 ? t('movedUp', { name: indexers[index].name }) : t('movedDown', { name: indexers[index].name }));
  };

  return (
    <section aria-labelledby="indexers-title" className="card space-y-4 p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="indexers-title" className="font-semibold text-text">{t('indexers.title')}</h2>
          <p className="text-xs text-text-muted">{t('indexers.intro')}</p>
        </div>
        {canEdit && editing === null && indexers.length > 0 && (
          <button type="button" onClick={() => setEditing('new')} className="btn-secondary flex items-center gap-1.5 text-sm">
            <PlusIcon className="h-4 w-4" aria-hidden /> {t('indexers.add')}
          </button>
        )}
      </div>

      <p role="status" className="sr-only">{status}</p>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}

      {indexers.length === 0 && editing === null && (
        <div className="rounded-md border border-dashed border-border px-6 py-8 text-center">
          <GlobeAltIcon className="mx-auto h-8 w-8 text-text-subtle" aria-hidden />
          <p className="mt-2 text-sm font-medium text-text">{t('indexers.empty')}</p>
          <p className="text-xs text-text-muted">{t('indexers.emptyHelp')}</p>
          {canEdit && (
            <button type="button" onClick={() => setEditing('new')} className="btn-primary mt-4 text-sm">
              {t('indexers.addFirst')}
            </button>
          )}
        </div>
      )}

      {indexers.length > 0 && (
        <ol className="divide-y divide-border-subtle">
          {indexers.map((x, i) =>
            editing !== 'new' && editing?.id === x.id ? (
              <li key={x.id} className="py-3">
                <IndexerForm journalId={journalId} indexer={x} onCancel={() => setEditing(null)} onDone={(v) => { onChange(v); setEditing(null); setStatus(t('nameSaved', { name: x.name })); }} />
              </li>
            ) : (
              <li key={x.id} className="flex items-center gap-3 py-3">
                {x.logo ? (
                  <img src={assetSrc(x.logo.url)} width={x.logo.width} height={x.logo.height} alt="" className="logo-plate h-10 w-16 flex-shrink-0 object-contain" />
                ) : (
                  <span aria-hidden className="h-10 w-16 flex-shrink-0 rounded bg-surface-sunken" />
                )}
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium text-text">{x.name}</p>
                  <p className="truncate text-xs text-text-muted">{x.url}</p>
                </div>
                {canEdit && (
                  <div className="flex flex-shrink-0 items-center gap-0.5">
                    <button type="button" onClick={() => move(i, -1)} disabled={i === 0} aria-label={t('moveUp', { name: x.name })} className="btn-ghost p-2 disabled:opacity-40">
                      <ArrowUpIcon className="h-4 w-4" aria-hidden />
                    </button>
                    <button type="button" onClick={() => move(i, 1)} disabled={i === indexers.length - 1} aria-label={t('moveDown', { name: x.name })} className="btn-ghost p-2 disabled:opacity-40">
                      <ArrowDownIcon className="h-4 w-4" aria-hidden />
                    </button>
                    <button type="button" onClick={() => setEditing(x)} aria-label={t('edit', { name: x.name })} className="btn-ghost p-2">
                      <PencilIcon className="h-4 w-4" aria-hidden />
                    </button>
                    {confirming === x.id ? (
                      <span className="ml-1 flex items-center gap-1">
                        <button type="button" onClick={() => { setConfirming(null); run(() => journalSiteApi.removeIndexer(journalId, x.id), t('nameRemoved', { name: x.name })); }} className="btn-danger px-2 py-1 text-xs">
                          {t('remove')}
                        </button>
                        <button type="button" onClick={() => setConfirming(null)} className="btn-ghost px-2 py-1 text-xs">{t('keep')}</button>
                      </span>
                    ) : (
                      <button type="button" onClick={() => setConfirming(x.id)} aria-label={t('removeName', { name: x.name })} className="btn-ghost p-2 text-danger">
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
        <IndexerForm journalId={journalId} indexer={null} onCancel={() => setEditing(null)} onDone={(v) => { onChange(v); setEditing(null); setStatus(t('indexers.added')); }} />
      )}
    </section>
  );
}
