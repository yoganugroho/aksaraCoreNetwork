'use client';

import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { useMutation, useQuery } from '@tanstack/react-query';
import { PaperAirplaneIcon } from '@heroicons/react/24/outline';

import MailSettingsForm from '@/components/MailSettingsForm';
import { apiErrorMessage, notificationsApi, type EmailStatusRead } from '@/lib/api';
import {
  TEST_EMAIL_POLL,
  isFinalEmailStatus,
  testEmailResult,
  type ResultTone,
} from '@/lib/notifications';

const TONE_CLASS: Record<ResultTone, string> = {
  ok: 'text-success',
  warn: 'text-warning',
  error: 'text-danger',
  pending: 'text-text-muted',
};

/** SUPER_ADMIN: the mail server, and system.test_email to yourself to check it. */
export default function TestEmailCard() {
  const t = useTranslations('testEmail');
  const [sent, setSent] = useState<EmailStatusRead | null>(null);
  const [gaveUp, setGaveUp] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const send = useMutation({
    mutationFn: async () => (await notificationsApi.sendTestEmail()).data,
    onMutate: () => {
      setSent(null);
      setGaveUp(false);
      setError(null);
    },
    onSuccess: setSent,
    onError: (e) => setError(apiErrorMessage(e, t('sendFailed'))),
  });

  const pendingId = sent && !isFinalEmailStatus(sent.email_status) ? sent.notification_id : null;
  const status = useQuery({
    queryKey: ['test-email', pendingId],
    queryFn: async () => (await notificationsApi.emailStatus(pendingId!)).data,
    enabled: pendingId !== null,
    refetchInterval: (q) =>
      gaveUp || isFinalEmailStatus(q.state.data?.email_status) ? false : TEST_EMAIL_POLL.intervalMs,
  });

  // Stop waiting after a minute: a missing worker leaves the row PENDING.
  useEffect(() => {
    if (!pendingId) return;
    const timer = setTimeout(() => setGaveUp(true), TEST_EMAIL_POLL.giveUpMs);
    return () => clearTimeout(timer);
  }, [pendingId]);

  const current = status.data ?? sent;
  const result = current ? testEmailResult(current, gaveUp, t) : null;
  const busy = send.isPending || result?.tone === 'pending';

  return (
    <div className="card p-6 mt-6">
      <h2 className="font-semibold text-text mb-1">{t('title')}</h2>
      <MailSettingsForm />
      <p className="text-sm mt-6 pt-6 mb-4 border-t border-border-subtle text-text-muted">{t('intro')}</p>
      <button type="button" onClick={() => send.mutate()} disabled={busy} className="btn-primary">
        <PaperAirplaneIcon className="w-4 h-4" />
        {busy ? t('sending') : t('send')}
      </button>
      <div aria-live="polite" className="mt-3 text-sm">
        {error && <p className="text-danger">{error}</p>}
        {result && <p className={TONE_CLASS[result.tone]}>{result.text}</p>}
      </div>
    </div>
  );
}
