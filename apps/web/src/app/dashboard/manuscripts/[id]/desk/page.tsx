'use client';

/**
 * Desk review (SPEC-editorial-workflow R3): the submission as staff see it,
 * then what can be done now. For the handling editor and the editors-in-chief.
 */
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useParams } from 'next/navigation';
import PageHeader from '@/components/PageHeader';
import SubmissionDetailView from '@/components/submission/SubmissionDetailView';
import DeskActions from '@/components/workflow/DeskActions';
import EditorsControl from '@/components/workflow/EditorsControl';
import SubmissionCheckPanel from '@/components/workflow/SubmissionCheckPanel';
import Timeline from '@/components/workflow/Timeline';
import { useAuth } from '@/contexts/AuthContext';
import { apiErrorMessage, journalSettingsApi } from '@/lib/api';
import { type DeskContext, canAssignEditors, submissionCheckAllowed } from '@/lib/workflow';
import { useDates, useStaffStateLabel } from '@/i18n/hooks';
import { workflowApi } from '@/lib/workflow-api';

export default function DeskReviewPage() {
  const { day: date } = useDates();
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const t = useTranslations('editorial');
  const tc = useTranslations('common');
  const staffStateLabel = useStaffStateLabel();
  const [context, setContext] = useState<DeskContext | null>(null);
  const [checkAllowed, setCheckAllowed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  const load = useCallback(() => {
    workflowApi.desk(id)
      .then((r) => {
        setContext(r.data);
        setVersion((v) => v + 1);
        // Only shows or hides the check button; the server decides anyway.
        journalSettingsApi.get(r.data.submission.journal_id)
          .then((s) => setCheckAllowed(submissionCheckAllowed(s.data)))
          .catch(() => setCheckAllowed(false));
      })
      .catch((err) => setError(apiErrorMessage(err, t('desk.loadFailed'), t('desk.forbidden'))));
  }, [id, t]);

  useEffect(load, [load]);

  const s = context?.submission;
  const title = s?.submitted?.texts[0]?.title;

  return (
    <div className="page">
      <PageHeader
        className="mb-6"
        eyebrow={s && (
          <Link href={`/dashboard/journals/${s.journal_id}/queue`} className="hover:underline">{t('desk.queueCrumb', { journal: s.journal_name })}</Link>
        )}
        title={s ? t('desk.titleOf', { number: s.display_number ?? t('submission.title') }) : t('desk.title')}
        description={title}
      />
      {error && <p role="alert" className="notice notice-danger">{error}</p>}
      {!context && !error && <p aria-busy="true" className="text-text-muted">{tc('loading')}</p>}

      {context && s && (
        <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_22rem]">
          <div className="min-w-0">
            <SubmissionDetailView detail={s} />
          </div>

          <aside className="space-y-8">
            <section className="space-y-1 text-sm">
              <p><span className="text-text-muted">{t('desk.state')}</span>{staffStateLabel(s.editorial_state)}</p>
              <p><span className="text-text-muted">{t('desk.version')}</span>{s.version_number}</p>
            </section>

            <DeskActions manuscriptId={id} context={context} onDone={load} />

            {checkAllowed && (
              <SubmissionCheckPanel manuscriptId={id} initial={context.submission_check} />
            )}

            <EditorsControl journalId={s.journal_id} manuscriptId={id}
              canManage={canAssignEditors(user, s.journal_id)} onChange={load} />

            {context.messages.length > 0 && (
              <section aria-labelledby="messages-heading">
                <h3 id="messages-heading" className="font-medium mb-2">{t('desk.messagesSent')}</h3>
                <ul className="space-y-3 text-sm">
                  {context.messages.map((m) => (
                    <li key={m.id}>
                      <details>
                        <summary className="cursor-pointer">
                          {m.kind === 'RETURN' ? t('desk.sentReturned', { date: date(m.sent_at) }) : t('desk.sentRejected', { date: date(m.sent_at) })}
                        </summary>
                        <p className="mt-2 whitespace-pre-line text-text-muted">{m.body}</p>
                      </details>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            <Timeline manuscriptId={id} refreshKey={version} />
          </aside>
        </div>
      )}
    </div>
  );
}
