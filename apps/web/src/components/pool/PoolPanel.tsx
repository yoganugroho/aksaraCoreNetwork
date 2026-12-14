'use client';

/**
 * The round's reviewer pool panel (tasks/pool-connector PC10; SPEC-pool-connector
 * R2–R4): the round's jobs and their status, posting a job, each open job's
 * applicants (confirm, or invite from a search), "Pay on ARN" while a job awaits
 * funding. Hidden while the pool is off (the jobs list is 404).
 */
import { useCallback, useEffect, useState } from 'react';
import { useFormatter, useTranslations } from 'next-intl';
import { useConfirm } from '@/components/ConfirmDialog';

import { apiErrorMessage } from '@/lib/api';
import { useDates } from '@/i18n/hooks';
import {
  POOL_BADGES,
  dollarsToCents,
  fundedButNotInvited,
  jobProblem,
  parseKeywords,
  poolIsOff,
  type PoolApplicant,
  type PoolFields,
  type PoolJob,
  type PoolReviewer,
} from '@/lib/pool';
import { poolApi } from '@/lib/pool-api';
import type { Assignment } from '@/lib/peer-review';

interface Props {
  manuscriptId: string;
  journalId: string;
  roundNumber: number;
  roundOpen: boolean;
  releasable: boolean;
  assignments: readonly Assignment[];
  onChange: () => void;
}

/** A fee in cents, as US dollars in the reader's locale. */
function useUsd() {
  const format = useFormatter();
  return (cents: number) => format.number(cents / 100, { style: 'currency', currency: 'USD' });
}

export default function PoolPanel({ manuscriptId, journalId, roundNumber, roundOpen, releasable, assignments, onChange }: Props) {
  const t = useTranslations('pool.round');
  const [jobs, setJobs] = useState<PoolJob[] | null>(null);
  const [off, setOff] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    poolApi.jobs(manuscriptId, roundNumber)
      .then((r) => setJobs(r.data))
      .catch((err) => (poolIsOff(err) ? setOff(true) : setError(apiErrorMessage(err, t('loadFailed')))));
  }, [manuscriptId, roundNumber, t]);

  useEffect(load, [load]);

  if (off) return null;

  const changed = () => {
    load();
    onChange();
  };
  const open = (jobs ?? []).filter((j) => j.status === 'OPEN');

  return (
    <section aria-labelledby="pool-heading" className="space-y-4">
      <h3 id="pool-heading" className="font-medium">{t('title')}</h3>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      {jobs && jobs.length === 0 && <p className="text-sm text-text-muted">{t('noJobs')}</p>}
      {jobs && jobs.length > 0 && (
        <ul className="divide-y divide-border rounded border border-border">
          {jobs.map((job) => (
            <JobRow key={job.id} job={job} manuscriptId={manuscriptId} roundNumber={roundNumber}
              notInvited={fundedButNotInvited(job, assignments)} onChange={changed} />
          ))}
        </ul>
      )}
      {roundOpen && jobs && (
        <>
          <PostJobForm manuscriptId={manuscriptId} journalId={journalId} roundNumber={roundNumber}
            releasable={releasable} onPosted={changed} />
          {open.length > 0 && (
            <PoolSearchForm manuscriptId={manuscriptId} journalId={journalId} roundNumber={roundNumber} openJobs={open} />
          )}
        </>
      )}
    </section>
  );
}

function JobRow({ job, manuscriptId, roundNumber, notInvited, onChange }: {
  job: PoolJob;
  manuscriptId: string;
  roundNumber: number;
  notInvited: boolean;
  onChange: () => void;
}) {
  const t = useTranslations('pool.round');
  const { day } = useDates();
  const usd = useUsd();
  const [showApplicants, setShowApplicants] = useState(false);

  return (
    <li className="p-3 space-y-2 text-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <span className="font-medium">{job.keywords.join(', ')}</span>
          <span className="block text-text-muted">
            {t('jobLine', {
              field: job.field,
              fee: job.free || job.fee_cents === null ? t('freeJob') : usd(job.fee_cents),
              days: job.deadline_days,
              country: job.country,
            })}
            {job.language && t('languageLine', { language: job.language })}
          </span>
        </div>
        <span className={`badge ${POOL_BADGES[job.status] ?? 'badge-neutral'}`}>{t(`status.${job.status}`)}</span>
      </div>

      {job.status === 'AWAITING_FUNDING' && (
        <div className="space-y-1">
          <p>
            {t('awaiting', { name: job.confirmed_name ?? '—' })}
            {job.funding_deadline && t('fundBy', { date: day(job.funding_deadline) })}
          </p>
          {job.pay_url ? (
            <a href={job.pay_url} target="_blank" rel="noopener noreferrer" className="btn-primary">{t('pay')}</a>
          ) : (
            <p className="text-text-muted">{t('payerOnly')}</p>
          )}
        </div>
      )}
      {job.status === 'AWAITING_ACCEPTANCE' && (
        <p>
          {t('awaitingAcceptance', { name: job.confirmed_name ?? '—' })}
          {job.acceptance_deadline && t('acceptBy', { date: day(job.acceptance_deadline) })}
        </p>
      )}
      {job.status === 'FUNDED' && !notInvited && <p className="text-text-muted">{t('funded', { name: job.confirmed_name ?? '—' })}</p>}
      {job.status === 'ACCEPTED' && !notInvited && <p className="text-text-muted">{t('accepted', { name: job.confirmed_name ?? '—' })}</p>}
      {notInvited && <p role="alert" className="notice notice-danger">{t('notInvited', { name: job.confirmed_name ?? '—' })}</p>}
      {job.status === 'EXPIRED' && <p className="text-text-muted">{t(job.free ? 'expiredFree' : 'expired')}</p>}

      {job.status === 'OPEN' && (
        <>
          <button type="button" className="btn-secondary" aria-expanded={showApplicants}
            onClick={() => setShowApplicants((v) => !v)}>
            {showApplicants ? t('hideApplicants') : t('showApplicants')}
          </button>
          {showApplicants && (
            <Applicants manuscriptId={manuscriptId} roundNumber={roundNumber} jobId={job.id} free={job.free}
              onConfirmed={onChange} />
          )}
        </>
      )}
    </li>
  );
}

function ReviewerCard({ r }: { r: PoolReviewer }) {
  const t = useTranslations('pool.round');
  const format = useFormatter();
  return (
    <div>
      <span className="font-medium">{r.name}</span>
      <span className="text-text-muted"> · {r.orcid} · {r.country}</span>
      {r.free_jobs && <span className="badge badge-neutral ml-2">{t('freeJobsBadge')}</span>}
      <span className="block text-text-muted">{t('reviewsIn', { languages: r.languages.join(', ') })}</span>
      <span className="block text-text-muted">
        {r.topics.join(', ')}
        {' · '}
        {t('record', { jobs: r.past_jobs, rating: r.rating == null ? '—' : format.number(r.rating, { maximumFractionDigits: 1 }) })}
      </span>
      {r.bio && <span className="block text-text-muted">{r.bio}</span>}
    </div>
  );
}

function Applicants({ manuscriptId, roundNumber, jobId, free, onConfirmed }: {
  manuscriptId: string;
  roundNumber: number;
  jobId: string;
  free: boolean;
  onConfirmed: () => void;
}) {
  const t = useTranslations('pool.round');
  const askConfirm = useConfirm();
  const [list, setList] = useState<PoolApplicant[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    poolApi.applicants(manuscriptId, roundNumber, jobId)
      .then((r) => setList(r.data.applicants))
      .catch((err) => setError(apiErrorMessage(err, t('applicantsFailed'))));
  }, [manuscriptId, roundNumber, jobId, t]);

  const confirm = async (a: PoolApplicant) => {
    const ask = a.warnings.length > 0
      ? t('confirmWithWarnings', { name: a.name, warnings: a.warnings.join(' ') })
      : t(free ? 'confirmFreeApplicant' : 'confirmApplicant', { name: a.name });
    if (!(await askConfirm({ title: ask }))) return;
    setBusy(a.reviewer_id);
    setError(null);
    try {
      await poolApi.confirm(manuscriptId, roundNumber, jobId, a.reviewer_id, a.warnings.length > 0);
      onConfirmed();
    } catch (err) {
      setError(apiErrorMessage(err, t('confirmFailed')));
    } finally {
      setBusy(null);
    }
  };

  if (error) return <p role="alert" className="text-danger">{error}</p>;
  if (!list) return <p aria-busy="true" className="text-text-muted">{t('loadingApplicants')}</p>;
  if (list.length === 0) return <p className="text-text-muted">{t('noApplicants')}</p>;
  return (
    <ul className="space-y-3">
      {list.map((a) => (
        <li key={a.reviewer_id} className="rounded border border-border-subtle p-2 space-y-1">
          <ReviewerCard r={a} />
          {a.blocked && <p className="text-danger">{a.blocked}</p>}
          {a.warnings.map((w) => <p key={w} className="text-warning">{w}</p>)}
          <button type="button" className="btn-secondary" disabled={Boolean(a.blocked) || busy !== null}
            onClick={() => confirm(a)}>
            {t('confirm')}
          </button>
        </li>
      ))}
    </ul>
  );
}

function PostJobForm({ manuscriptId, journalId, roundNumber, releasable, onPosted }: {
  manuscriptId: string;
  journalId: string;
  roundNumber: number;
  releasable: boolean;
  onPosted: () => void;
}) {
  const t = useTranslations('pool.round');
  const usd = useUsd();
  const [fields, setFields] = useState<PoolFields | null>(null);
  const empty = { field: '', keywords: '', language: '', free: false, fee: '', days: '21' };
  const [form, setForm] = useState(empty);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    poolApi.fields(journalId)
      .then((r) => {
        setFields(r.data);
        setForm((f) => (f.language ? f : { ...f, language: r.data.languages[0] ?? '' }));
      })
      .catch((err) => setError(apiErrorMessage(err, t('fieldsFailed'))));
  }, [journalId, t]);

  const chosen = fields?.fields.find((f) => f.id === form.field);
  const floor = fields?.floor_cents ?? 2000;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const problem = jobProblem(form, floor);
    if (problem) {
      setError(t(problem, { floor: usd(floor) }));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await poolApi.post(manuscriptId, roundNumber, {
        field: form.field,
        keywords: parseKeywords(form.keywords),
        language: form.language.trim(),
        ...(form.free ? { free: true } : { fee_cents: dollarsToCents(form.fee)! }),
        deadline_days: Number(form.days),
      });
      setForm({ ...empty, language: fields?.languages[0] ?? '' });
      onPosted();
    } catch (err) {
      setError(apiErrorMessage(err, t('postFailed')));
    } finally {
      setBusy(false);
    }
  };

  if (!releasable) return <p className="text-sm text-text-muted">{t('needCopy')}</p>;

  return (
    <form onSubmit={submit} className="space-y-3 rounded border border-border p-3 text-sm">
      <h4 className="font-medium">{t('postTitle')}</h4>
      <p className="text-text-muted">{t('listingNote')}</p>
      <div>
        <label htmlFor="pool-field" className="label-base">{t('field')}</label>
        <select id="pool-field" className="input-base w-full" value={form.field}
          onChange={(e) => setForm({ ...form, field: e.target.value })}>
          <option value="">{t('chooseField')}</option>
          {fields?.fields.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
        </select>
      </div>
      <div>
        <label htmlFor="pool-keywords" className="label-base">{t('keywords')}</label>
        <input id="pool-keywords" className="input-base w-full" value={form.keywords}
          onChange={(e) => setForm({ ...form, keywords: e.target.value })} aria-describedby="pool-keywords-hint" />
        <p id="pool-keywords-hint" className="text-xs text-text-subtle mt-1">{t('keywordsHint')}</p>
      </div>
      <div>
        <label htmlFor="pool-language" className="label-base">{t('language')}</label>
        <input id="pool-language" className="input-base w-32" list="pool-languages" value={form.language}
          onChange={(e) => setForm({ ...form, language: e.target.value })} aria-describedby="pool-language-hint" />
        <datalist id="pool-languages">
          {fields?.languages.map((l) => <option key={l} value={l} />)}
        </datalist>
        <p id="pool-language-hint" className="text-xs text-text-subtle mt-1">{t('languageHint')}</p>
      </div>
      {fields?.free_jobs_allowed && (
        <label className="flex items-start gap-2">
          <input type="checkbox" className="mt-1" checked={form.free}
            onChange={(e) => setForm({ ...form, free: e.target.checked })} />
          <span>{t('free')}<span className="block text-xs text-text-subtle">{t('freeHint')}</span></span>
        </label>
      )}
      <div className="flex flex-wrap gap-3">
        {!form.free && (
          <div>
            <label htmlFor="pool-fee" className="label-base">{t('fee')}</label>
            <input id="pool-fee" inputMode="decimal" className="input-base w-32" value={form.fee}
              onChange={(e) => setForm({ ...form, fee: e.target.value })} aria-describedby="pool-fee-hint" />
          </div>
        )}
        <div>
          <label htmlFor="pool-days" className="label-base">{t('days')}</label>
          <input id="pool-days" type="number" min={1} max={365} className="input-base w-24" value={form.days}
            onChange={(e) => setForm({ ...form, days: e.target.value })} />
        </div>
      </div>
      {!form.free && (
        <p id="pool-fee-hint" className="text-xs text-text-subtle">
          {chosen
            ? t('suggested', { min: usd(chosen.suggested_min_cents), max: usd(chosen.suggested_max_cents), floor: usd(floor) })
            : t('floor', { floor: usd(floor) })}
        </p>
      )}
      <p className="notice notice-info">{t('countryNote')}</p>
      <button type="submit" className="btn-primary" disabled={busy || !fields}>{busy ? t('posting') : t('post')}</button>
      {error && <p role="alert" className="text-danger">{error}</p>}
    </form>
  );
}

function PoolSearchForm({ manuscriptId, journalId, roundNumber, openJobs }: {
  manuscriptId: string;
  journalId: string;
  roundNumber: number;
  openJobs: PoolJob[];
}) {
  const t = useTranslations('pool.round');
  const [topic, setTopic] = useState('');
  const [jobId, setJobId] = useState(openJobs[0].id);
  const [found, setFound] = useState<PoolReviewer[] | null>(null);
  const [invited, setInvited] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const job = openJobs.find((j) => j.id === jobId) ?? openJobs[0];

  const search = async (e: React.FormEvent) => {
    e.preventDefault();
    if (topic.trim().length < 2) return;
    setBusy(true);
    setError(null);
    try {
      setFound((await poolApi.search(journalId, topic.trim(), job.field)).data.reviewers);
    } catch (err) {
      setError(apiErrorMessage(err, t('searchFailed')));
    } finally {
      setBusy(false);
    }
  };

  const invite = async (r: PoolReviewer) => {
    setBusy(true);
    setError(null);
    try {
      await poolApi.invite(manuscriptId, roundNumber, job.id, r.reviewer_id);
      setInvited(new Set(invited).add(r.reviewer_id));
    } catch (err) {
      setError(apiErrorMessage(err, t('inviteFailed')));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={search} className="space-y-3 rounded border border-border p-3 text-sm">
      <h4 className="font-medium">{t('searchTitle')}</h4>
      <p className="text-text-muted">{t('searchIntro')}</p>
      {openJobs.length > 1 && (
        <div>
          <label htmlFor="pool-job" className="label-base">{t('forJob')}</label>
          <select id="pool-job" className="input-base w-full" value={job.id} onChange={(e) => setJobId(e.target.value)}>
            {openJobs.map((j) => <option key={j.id} value={j.id}>{j.keywords.join(', ')}</option>)}
          </select>
        </div>
      )}
      <div className="flex flex-wrap items-end gap-2">
        <div className="flex-1 min-w-[12rem]">
          <label htmlFor="pool-topic" className="label-base">{t('topic')}</label>
          <input id="pool-topic" className="input-base w-full" value={topic} minLength={2} maxLength={200}
            onChange={(e) => setTopic(e.target.value)} />
        </div>
        <button type="submit" className="btn-secondary" disabled={busy}>{t('search')}</button>
      </div>
      {error && <p role="alert" className="text-danger">{error}</p>}
      {found && found.length === 0 && <p className="text-text-muted">{t('noResults')}</p>}
      {found && found.length > 0 && (
        <ul className="space-y-3">
          {found.map((r) => (
            <li key={r.reviewer_id} className="rounded border border-border-subtle p-2 space-y-1">
              <ReviewerCard r={r} />
              {invited.has(r.reviewer_id) ? (
                <p className="text-success">{t('invited')}</p>
              ) : (
                <button type="button" className="btn-secondary" disabled={busy} onClick={() => invite(r)}>
                  {t('invite')}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </form>
  );
}
