'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useParams } from 'next/navigation';
import { apiErrorMessage, manuscriptsApi, ManuscriptDetail, ReviewResult, journalsApi, JournalRead, aiProvidersApi, AIProviderConfigRead, domainFrameworksApi, FrameworkRead } from '@/lib/api';
import { refusalMessage } from '@/lib/ai-runs';
import {
  ArrowLeftIcon,
  DocumentArrowDownIcon,
  DocumentMagnifyingGlassIcon,
  CheckCircleIcon,
  ExclamationTriangleIcon,
  XCircleIcon,
  ClockIcon,
  ArrowPathIcon,
  ChevronDownIcon,
  ChevronUpIcon,
  PencilSquareIcon,
} from '@heroicons/react/24/outline';


// ── Score Ring component ──────────────────────────────────────────────────
function ScoreRing({ score, label }: { score: number; label: string }) {
  const pct = (score / 10) * 100;
  const color = score >= 7 ? 'stroke-success' : score >= 4 ? 'stroke-warning' : 'stroke-danger';
  const r = 22;
  const circ = 2 * Math.PI * r;
  const dash = (pct / 100) * circ;

  return (
    <div className="flex flex-col items-center gap-2">
      <div className="relative w-14 h-14">
        <svg className="w-14 h-14 -rotate-90" viewBox="0 0 56 56">
          <circle cx="28" cy="28" r={r} fill="none" className="stroke-border" strokeWidth="4" />
          <circle
            cx="28" cy="28" r={r} fill="none"
            className={`transition-[stroke-dasharray] duration-700 ${color}`} strokeWidth="4"
            strokeDasharray={`${dash} ${circ}`}
            strokeLinecap="round"
          />
        </svg>
        <span className="absolute inset-0 flex items-center justify-center font-bold text-sm text-text">
          {score}
        </span>
      </div>
      <span className="text-xs text-center text-text-muted max-w-20">{label}</span>
    </div>
  );
}

// ── Recommendation label ──────────────────────────────────────────────────
// Labels are manuscripts.report.recommendation.<key> in messages/en.json
const recConfig = {
  accept:         { color: 'text-success', icon: CheckCircleIcon,      bg: 'bg-success/5 border-success/30' },
  minor_revision: { color: 'text-info', icon: ClockIcon,            bg: 'bg-info/5 border-info/30' },
  major_revision: { color: 'text-warning',  icon: ExclamationTriangleIcon, bg: 'bg-warning/5 border-warning/30' },
  reject:         { color: 'text-danger',   icon: XCircleIcon,          bg: 'bg-danger/5 border-danger/30' },
};

// ── Collapsible section ───────────────────────────────────────────────────
function Section({ title, items, color }: { title: string; items: string[]; color: string }) {
  const [open, setOpen] = useState(true);
  if (!items.length) return null;
  return (
    <div className="card overflow-hidden">
      <button
        className="w-full flex items-center justify-between p-5 hover:bg-surface-hover transition-colors"
        onClick={() => setOpen((o) => !o)}
      >
        <div className="flex items-center gap-2">
          <div className={`w-2 h-2 rounded-full bg-current ${color}`} />
          <span className="font-semibold text-text text-sm">{title}</span>
          <span className="badge badge-neutral ml-1">{items.length}</span>
        </div>
        {open ? <ChevronUpIcon className="w-4 h-4 text-text-muted" /> : <ChevronDownIcon className="w-4 h-4 text-text-muted" />}
      </button>
      {open && (
        <ul className="px-5 pb-5 space-y-3 border-t border-border">
          {items.map((item, i) => (
            <li key={i} className="flex gap-3 text-sm pt-3 text-text">
              <span className={`flex-shrink-0 mt-0.5 w-5 h-5 rounded-full flex items-center justify-center text-xs font-semibold tabular-nums bg-surface-sunken ${color}`}>
                {i + 1}
              </span>
              {item}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ── Review Report ─────────────────────────────────────────────────────────
function ReviewReport({ result }: { result: ReviewResult }) {
  const t = useTranslations('manuscripts.report');
  const recKey = result.recommendation in recConfig ? result.recommendation : 'major_revision';
  const rec = recConfig[recKey];
  const RecIcon = rec.icon;
  const scores = result.scores;

  return (
    <div className="space-y-6 animate-fade-in">
      {/* Recommendation banner */}
      <div className={`card p-6 flex items-center gap-4 ${rec.bg}`}>
        <RecIcon className={`w-8 h-8 flex-shrink-0 ${rec.color}`} aria-hidden />
        <div className="flex-1">
          <p className="text-xs font-medium mb-1 text-text-muted">
            {t('aiRecommendation')}
          </p>
          <p className={`font-display font-semibold text-xl ${rec.color}`}>
            {t(`recommendation.${recKey}`)}
          </p>
          {result.recommendation_justification && (
            <p className="text-sm mt-3 leading-relaxed text-text-muted">
              {result.recommendation_justification}
            </p>
          )}
        </div>
        {result._provider && (
          <div className="text-right text-xs text-text-muted">
            <p>{result._provider}</p>
            <p>{result._model}</p>
          </div>
        )}
      </div>

      {/* Score rings */}
      {scores && (
        <div className="card p-6">
          <h3 className="font-semibold text-text text-sm mb-6">{t('scores')}</h3>
          <div className="flex flex-wrap gap-6 justify-center">
            {Object.entries(scores).map(([key, val]) => (
              <ScoreRing
                key={key}
                score={val as number}
                label={key.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())}
              />
            ))}
          </div>
        </div>
      )}

      {/* Summary */}
      {result.summary && (
        <div className="card p-6">
          <h3 className="font-semibold text-text text-sm mb-3">{t('summary')}</h3>
          <p className="text-sm leading-relaxed mb-4 text-text">
            {t.rich('findings', { text: result.summary.objective_methodology_findings, b: (chunks) => <strong className="text-text">{chunks}</strong> })}
          </p>
          <p className="text-sm leading-relaxed text-text">
            {t.rich('contribution', { text: result.summary.main_contribution, b: (chunks) => <strong className="text-text">{chunks}</strong> })}
          </p>
        </div>
      )}

      {/* Detailed Evaluation */}
      {result.detailed_evaluation && (
        <div className="card p-6">
          <h3 className="font-semibold text-text text-sm mb-4">{t('evaluation')}</h3>
          <div className="space-y-6">
            {Object.entries(result.detailed_evaluation).map(([key, value]) => (
              <div key={key} className="border-l-2 pl-4 border-border">
                <p className="text-xs font-semibold text-text mb-2">
                  {key.replace(/_/g, ' ')}
                </p>
                <p className="text-sm leading-relaxed text-text">
                  {value}
                </p>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Sections */}
      <Section title={t('required')} items={result.required_revisions || []} color="text-warning" />
      <Section title={t('major')} items={result.major_comments || []} color="text-danger" />
      <Section title={t('minor')} items={result.minor_comments || []} color="text-info" />
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────
export default function ManuscriptDetailPage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations('manuscripts');
  const tai = useTranslations('ai');
  const [manuscript, setManuscript] = useState<ManuscriptDetail | null>(null);
  const [journals, setJournals] = useState<JournalRead[]>([]);
  const [selectedJournalId, setSelectedJournalId] = useState<string>('');
  const [providers, setProviders] = useState<AIProviderConfigRead[]>([]);
  const [selectedProvider, setSelectedProvider] = useState<string>('');
  const [frameworks, setFrameworks] = useState<FrameworkRead[]>([]);
  const [selectedFrameworkId, setSelectedFrameworkId] = useState<string>('');
  const [isLoading, setIsLoading] = useState(true);
  const [isStartingReview, setIsStartingReview] = useState(false);
  const [reviewError, setReviewError] = useState('');

  const loadManuscript = useCallback(async () => {
    try {
      const { data } = await manuscriptsApi.get(id);
      setManuscript(data);
    } catch {
      // handle 404 or other errors
    }
  }, [id]);

  const loadManuscriptAndJournals = useCallback(async () => {
    try {
      const [manuscriptRes, journalsRes, providersRes, frameworksRes] = await Promise.all([
        manuscriptsApi.get(id),
        journalsApi.list(),
        aiProvidersApi.list(),
        domainFrameworksApi.list()
      ]);
      setManuscript(manuscriptRes.data);
      setJournals(journalsRes.data);
      setProviders(providersRes.data.items.filter(p => p.is_active));
      setFrameworks(frameworksRes.data);
    } catch {
      // handle 404 or other errors
    } finally {
      setIsLoading(false);
    }
  }, [id]);

  useEffect(() => {
    loadManuscriptAndJournals();
  }, [loadManuscriptAndJournals]);

  // Poll every 5s while PROCESSING
  const isProcessing = manuscript?.status === 'PROCESSING';
  useEffect(() => {
    if (!isProcessing) return;
    const interval = setInterval(loadManuscript, 5000);
    return () => clearInterval(interval);
  }, [isProcessing, loadManuscript]);

  const handleStartReview = async () => {
    setReviewError('');
    setIsStartingReview(true);
    try {
      await manuscriptsApi.startReview(id, {
        journal_id: selectedJournalId || undefined,
        provider: selectedProvider || undefined,
        framework_id: selectedFrameworkId || undefined
      });
      // Immediately refresh
      await loadManuscript();
    } catch (err: unknown) {
      setReviewError(refusalMessage(err, tai) ?? apiErrorMessage(err, t('page.startFailed')));
    } finally {
      setIsStartingReview(false);
    }
  };

  if (isLoading) {
    return (
      <div className="page">
        <div className="skeleton h-6 w-32 rounded mb-8" />
        <div className="skeleton h-40 rounded-md mb-6" />
        <div className="skeleton h-60 rounded-md" />
      </div>
    );
  }

  if (!manuscript) {
    return (
      <div className="page text-center">
        <p className="text-text">{t('page.notFound')}</p>
        <Link href="/dashboard" className="btn-secondary mt-4 inline-block">{t('page.back')}</Link>
      </div>
    );
  }

  // Find the latest successful review job
  const latestReview = manuscript.ai_jobs.find(
    (j) => j.job_type === 'FULL_REVIEW' && j.status === 'SUCCESS' && j.result
  );
  const processingJob = manuscript.ai_jobs.find(
    (j) => j.status === 'RUNNING' || j.status === 'PENDING'
  );

  return (
    <div className="page">
      {/* Back + title */}
      <div className="flex items-center gap-3 mb-6">
        <Link href="/dashboard" className="btn-ghost px-2 py-2" aria-label={t('page.backLabel')}>
          <ArrowLeftIcon className="w-5 h-5" aria-hidden />
        </Link>
        <div className="flex-1 min-w-0">
          <h1 className="font-display font-semibold text-xl text-text truncate">
            {manuscript.title || manuscript.original_filename}
          </h1>
          {manuscript.abstract && (
            <p className="text-sm mt-1 line-clamp-2 text-text-muted">
              {manuscript.abstract}
            </p>
          )}
        </div>
      </div>

      {/* Meta + actions */}
      <div className="card p-5 mb-6 flex flex-wrap items-center gap-4">
        <div className="flex-1 flex flex-wrap gap-6 text-sm">
          <div>
            <p className="text-xs mb-1 text-text-muted">{t('page.file')}</p>
            <p className="text-text">{manuscript.original_filename}</p>
          </div>
          <div>
            <p className="text-xs mb-1 text-text-muted">{t('page.status')}</p>
            <p className={`status-${manuscript.status} font-medium`}>{t(`list.status.${manuscript.status}`)}</p>
          </div>
          <div>
            <p className="text-xs mb-1 text-text-muted">{t('page.reviews')}</p>
            <p className="text-text">{manuscript.ai_jobs.length}</p>
          </div>
        </div>

        {/* Action buttons */}
        <div className="flex flex-col sm:flex-row items-center gap-3 w-full sm:w-auto mt-4 sm:mt-0">
          {(manuscript.status === 'UPLOADED' || manuscript.status === 'REVIEWED' || manuscript.status === 'FAILED') && journals.length > 0 && (
            <select
              value={selectedJournalId}
              onChange={(e) => setSelectedJournalId(e.target.value)}
              className="input-base text-sm py-2 px-3 w-full sm:w-48 appearance-none bg-surface-sunken border border-border"
            >
              <option value="">{t('page.noJournal')}</option>
              {journals.map((j) => (
                <option key={j.id} value={j.id}>{j.name}</option>
              ))}
            </select>
          )}

          {selectedJournalId && (
            <p className="text-xs text-text-muted w-full sm:w-48">
              {t('page.guidelinesNote')}
            </p>
          )}

          {(manuscript.status === 'UPLOADED' || manuscript.status === 'REVIEWED' || manuscript.status === 'FAILED') && providers.length > 0 && (
            <select
              value={selectedProvider}
              onChange={(e) => setSelectedProvider(e.target.value)}
              className="input-base text-sm py-2 px-3 w-full sm:w-48 capitalize appearance-none bg-surface-sunken border border-border"
            >
              <option value="">{t('page.defaultProvider')}</option>
              {providers.map((p) => (
                <option key={p.id} value={p.provider}>{p.provider}</option>
              ))}
            </select>
          )}

          {(manuscript.status === 'UPLOADED' || manuscript.status === 'REVIEWED' || manuscript.status === 'FAILED') && frameworks.length > 0 && (
            <select
              value={selectedFrameworkId}
              onChange={(e) => setSelectedFrameworkId(e.target.value)}
              aria-label={t('page.framework')}
              className="input-base text-sm py-2 px-3 w-full sm:w-48 appearance-none bg-surface-sunken border border-border"
            >
              <option value="">{t('page.noFramework')}</option>
              {frameworks.map((f) => (
                <option key={f.id} value={f.id}>{f.name}</option>
              ))}
            </select>
          )}

          {manuscript.download_url && (
            <a href={manuscript.download_url} target="_blank" rel="noopener noreferrer"
              className="btn-secondary flex items-center justify-center gap-2 text-sm w-full sm:w-auto">
              <DocumentArrowDownIcon className="w-4 h-4" />
              {t('page.download')}
            </a>
          )}
          {(manuscript.status === 'UPLOADED' || manuscript.status === 'REVIEWED' || manuscript.status === 'FAILED') && (
            <button
              onClick={handleStartReview}
              disabled={isStartingReview}
              className="btn-primary flex items-center gap-2 text-sm"
            >
              {isStartingReview ? (
                <>
                  <ArrowPathIcon className="w-4 h-4 animate-spin" />
                  {t('page.starting')}
                </>
              ) : (
                <>
                  <DocumentMagnifyingGlassIcon className="w-4 h-4" aria-hidden />
                  {manuscript.status === 'REVIEWED' ? t('page.rereview') : t('page.startReview')}
                </>
              )}
            </button>
          )}
          {manuscript.status === 'REVIEWED' && (
            <Link
              href={`/dashboard/manuscripts/${id}/review`}
              className="btn-secondary flex items-center gap-2 text-sm"
            >
              <PencilSquareIcon className="w-4 h-4" />
              {t('page.workspace')}
            </Link>
          )}
        </div>
      </div>

      {reviewError && (
        <div className="mb-4 px-4 py-3 rounded-md text-sm bg-danger/10 border border-danger/30 text-danger">
          {reviewError}
        </div>
      )}

      {/* Processing state */}
      {(manuscript.status === 'PROCESSING' || processingJob) && (
        <div role="status" className="card p-8 text-center mb-6">
          <p className="font-semibold text-text mb-1">{t('page.reviewing')}</p>
          <p className="text-sm text-text-muted">{t('page.reviewingHelp')}</p>
        </div>
      )}

      {/* Review report */}
      {latestReview?.result && (
        <ReviewReport result={latestReview.result as ReviewResult} />
      )}

      {/* Empty state - no review yet */}
      {!latestReview && manuscript.status === 'UPLOADED' && !processingJob && (
        <div className="card p-12 text-center">
          <DocumentMagnifyingGlassIcon className="w-10 h-10 mx-auto mb-4 text-text-subtle" aria-hidden />
          <p className="font-medium text-text mb-2">{t('page.noReview')}</p>
          <p className="text-sm mb-6 text-text-muted">{t('page.noReviewHelp')}</p>
          <p className="text-xs text-text-subtle">
            {t.rich('page.providerHint', { link: (chunks) => <Link className="text-brand" href="/dashboard/providers">{chunks}</Link> })}
          </p>
        </div>
      )}
    </div>
  );
}
