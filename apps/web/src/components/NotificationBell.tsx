'use client';

import { useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslations } from 'next-intl';
import { BellIcon } from '@heroicons/react/24/outline';

import { notificationsApi, type NotificationRead } from '@/lib/api';
import { UNREAD_COUNT_POLL, badgeText, safeLinkPath } from '@/lib/notifications';
import { useDates } from '@/i18n/hooks';

const ALL = ['notifications'];
const COUNT = ['notifications', 'unread-count'];
const LATEST = ['notifications', 'latest'];

/** Unread badge plus a dropdown of the latest 10 notifications (SPEC-notifications R6). */
export default function NotificationBell() {
  const t = useTranslations('notifications');
  const tc = useTranslations('common');
  const { relative } = useDates();
  const [open, setOpen] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const router = useRouter();
  const queryClient = useQueryClient();

  const count = useQuery({
    queryKey: COUNT,
    queryFn: async () => (await notificationsApi.unreadCount()).data.count,
    ...UNREAD_COUNT_POLL,
  });
  const latest = useQuery({
    queryKey: LATEST,
    queryFn: async () => (await notificationsApi.list({ limit: 10 })).data,
    enabled: open,
  });

  const refresh = () => queryClient.invalidateQueries({ queryKey: ALL });
  const markRead = useMutation({
    mutationFn: (id: string) => notificationsApi.markRead(id),
    onSuccess: refresh,
  });
  const markAllRead = useMutation({
    mutationFn: () => notificationsApi.markAllRead(),
    onSuccess: refresh,
  });

  // Close on a click outside the panel or on Escape.
  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (panel.current && !panel.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    document.addEventListener('mousedown', onClick);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onClick);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const openItem = async (n: NotificationRead) => {
    setOpen(false);
    if (!n.read_at) {
      try {
        await markRead.mutateAsync(n.id);
      } catch {
        // Still navigate; the badge corrects itself on the next poll.
      }
    }
    const path = safeLinkPath(n.link_path);
    if (path) router.push(path);
  };

  const unread = count.data ?? 0;
  const badge = badgeText(unread);
  const items = latest.data ?? [];

  return (
    <div className="relative" ref={panel}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label={unread ? t('unread', { count: unread }) : t('title')}
        aria-haspopup="true"
        aria-expanded={open}
        className="btn-ghost relative p-2"
      >
        <BellIcon className="w-5 h-5" aria-hidden />
        {badge && (
          <span className="absolute -top-0.5 -right-0.5 min-w-[1.1rem] h-[1.1rem] px-1 rounded-full bg-brand text-on-brand text-[10px] font-semibold leading-[1.1rem] text-center tabular-nums">
            {badge}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 top-full mt-2 w-80 max-w-[calc(100vw-2rem)] card shadow-overlay z-50 overflow-hidden origin-top-right animate-pop-in">
          <div className="flex items-center justify-between px-4 py-3 border-b border-border">
            <p className="text-sm font-semibold text-text">{t('title')}</p>
            <button
              type="button"
              onClick={() => markAllRead.mutate()}
              disabled={!unread || markAllRead.isPending}
              className="link text-xs cursor-pointer disabled:opacity-40 disabled:cursor-default disabled:no-underline"
            >
              {t('markAllRead')}
            </button>
          </div>

          <div className="max-h-96 overflow-y-auto">
            {latest.isLoading && (
              <p className="px-4 py-6 text-sm text-center text-text-muted">{tc('loading')}</p>
            )}
            {latest.isError && (
              <p className="px-4 py-6 text-sm text-center text-danger">{t('failed')}</p>
            )}
            {latest.isSuccess && items.length === 0 && (
              <p className="px-4 py-6 text-sm text-center text-text-muted">{t('empty')}</p>
            )}
            {items.map((n) => (
              <button
                key={n.id}
                type="button"
                onClick={() => openItem(n)}
                className="w-full text-left flex gap-3 px-4 py-3 border-b border-border-subtle last:border-b-0 hover:bg-surface-hover transition-colors cursor-pointer"
              >
                <span
                  aria-hidden
                  className={`mt-1.5 w-2 h-2 rounded-full flex-shrink-0 ${n.read_at ? 'bg-transparent' : 'bg-brand'}`}
                />
                <span className="min-w-0 flex-1">
                  <span className={`block text-sm truncate ${n.read_at ? 'text-text-muted' : 'text-text font-medium'}`}>
                    {n.subject}
                    {!n.read_at && <span className="sr-only">{t('unreadMark')}</span>}
                  </span>
                  <span className="block text-xs mt-0.5 text-text-subtle">
                    {relative(n.created_at)}
                  </span>
                </span>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
