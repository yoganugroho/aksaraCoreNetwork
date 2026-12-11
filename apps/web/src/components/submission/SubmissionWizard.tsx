'use client';

/**
 * The journal submission wizard (SPEC-submissions R1, task S10). Each step
 * loads the draft and saves through its own endpoint, so leaving and coming
 * back resumes where the author was. The step is in `?step=`.
 */
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useTranslations } from 'next-intl';
import PageHeader from '@/components/PageHeader';
import { apiErrorMessage } from '@/lib/api';
import {
  type Draft,
  nextStep,
  previousStep,
  type Step,
  stepOf,
  stepsFor,
} from '@/lib/submissions';
import { submissionsApi } from '@/lib/submissions-api';
import StartStep from './StartStep';
import FilesStep from './FilesStep';
import DetailsStep from './DetailsStep';
import AuthorsStep from './AuthorsStep';
import DeclarationsStep from './DeclarationsStep';
import ReviewersStep from './ReviewersStep';
import CheckStep from './CheckStep';

export interface StepProps {
  draft: Draft;
  reload: () => Promise<void>;
  /** Locked while co-authors confirm, or once submitted. */
  locked: boolean;
}

const STEP_COMPONENTS: Record<Step, (p: StepProps) => React.ReactNode> = {
  start: StartStep,
  files: FilesStep,
  details: DetailsStep,
  authors: AuthorsStep,
  declarations: DeclarationsStep,
  reviewers: ReviewersStep,
  check: CheckStep,
};

export default function SubmissionWizard({ id }: { id: string }) {
  const router = useRouter();
  const params = useSearchParams();
  const t = useTranslations('submissions');
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);

  const reload = useCallback(async () => {
    try {
      setDraft((await submissionsApi.get(id)).data);
      setError(null);
    } catch (err) {
      setError(apiErrorMessage(err, t('wizard.loadFailed')));
    }
  }, [id, t]);

  useEffect(() => {
    reload();
  }, [reload]);

  if (error) return <p className="notice notice-danger">{error}</p>;
  if (!draft) {
    return <p className="text-text-muted" aria-busy="true">{t('wizard.loading')}</p>;
  }

  const steps = stepsFor(draft.journal);
  const step = stepOf(params.get('step'), steps);
  const go = (s: Step | null) => s && router.push(`/dashboard/submissions/${id}/edit?step=${s}`);
  const submitted = draft.editorial_state !== 'DRAFT' && draft.editorial_state !== 'REVISION_REQUESTED'
    && draft.editorial_state !== 'RETURNED_TO_AUTHOR';
  const locked = submitted || draft.waiting_for_coauthors;
  const Current = STEP_COMPONENTS[step];

  const cancelWait = async () => {
    setCancelling(true);
    try {
      await submissionsApi.cancelWait(id);
      await reload();
    } catch (err) {
      setError(apiErrorMessage(err, t('wizard.cancelFailed')));
    } finally {
      setCancelling(false);
    }
  };

  return (
    <div className="page">
      <PageHeader
        className="mb-6"
        eyebrow={t('wizard.eyebrow', { journal: draft.journal.name })}
        title={draft.version_number > 1 ? t('wizard.revision', { version: draft.version_number }) : t('wizard.title')}
        description={t('wizard.description')}
      />

      {draft.waiting_for_coauthors && (
        <div role="status" className="notice notice-info mb-6 flex flex-wrap items-center justify-between gap-3">
          <span>{t('wizard.waiting')}</span>
          <button type="button" className="btn-secondary text-sm" onClick={cancelWait} disabled={cancelling}>
            {cancelling ? t('wizard.cancelling') : t('wizard.cancel')}
          </button>
        </div>
      )}
      {submitted && (
        <p role="status" className="notice notice-success mb-6">
          {t.rich('wizard.submitted', { link: (chunks) => <Link href="/dashboard" className="underline">{chunks}</Link> })}
        </p>
      )}

      <div className="grid gap-6 lg:grid-cols-[14rem_1fr]">
        <nav aria-label={t('wizard.stepsLabel')}>
          <ol className="space-y-1">
            {steps.map((s, i) => (
              <li key={s}>
                <Link
                  href={`/dashboard/submissions/${id}/edit?step=${s}`}
                  aria-current={s === step ? 'step' : undefined}
                  className={`block rounded px-3 py-2 text-sm ${
                    s === step ? 'bg-surface-sunken font-medium' : 'text-text-muted hover:text-text'
                  }`}
                >
                  {t('wizard.step', { number: i + 1, name: t(`steps.${s}`) })}
                </Link>
              </li>
            ))}
          </ol>
        </nav>

        <section className="card p-6" aria-labelledby="step-title">
          <h2 id="step-title" className="text-lg font-semibold mb-4">{t(`steps.${step}`)}</h2>
          <Current draft={draft} reload={reload} locked={locked} />
          <div className="mt-8 flex justify-between">
            {previousStep(step, steps) ? (
              <button type="button" className="btn-ghost" onClick={() => go(previousStep(step, steps))}>
                {t('wizard.back')}
              </button>
            ) : <span />}
            {nextStep(step, steps) && (
              <button type="button" className="btn-primary" onClick={() => go(nextStep(step, steps))}>
                {t('wizard.next', { name: t(`steps.${nextStep(step, steps)!}`) })}
              </button>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
