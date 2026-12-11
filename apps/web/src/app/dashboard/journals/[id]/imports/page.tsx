'use client';

/**
 * OJS imports for the journal manager (tasks/ojs-import OI9; SPEC-ojs-import
 * R1-R8): upload an OJS native XML export, follow the run while the worker
 * reads it, read the dry-run report, fill gaps, confirm, then read the
 * field-by-field check and the old OJS addresses.
 */
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { ArrowLeftIcon, ArrowUpTrayIcon } from '@heroicons/react/24/outline';
import PageHeader from '@/components/PageHeader';
import { useAuth } from '@/contexts/AuthContext';
import { apiErrorMessage } from '@/lib/api';
import { canEditJournal } from '@/lib/journalAccess';
import {
  articleRows,
  canConfirm,
  canEditFills,
  confirmBlocker,
  doiLinksLine,
  fillsBody,
  fillsFrom,
  isWorking,
  notImportedRows,
  resultLine,
  summaryLine,
  type ArticleRow,
  type DoiLinksResult,
  type FillsForm,
  type ImportRun,
  type ImportRunRow,
  type RunStatus,
} from '@/lib/ojs-import';
import { ojsImportApi } from '@/lib/ojs-import-api';
import { useDates } from '@/i18n/hooks';

type LoadState = 'loading' | 'ready' | 'forbidden' | 'off' | 'error';
const POLL_MS = 3000;

const STATUS_BADGE: Record<RunStatus, string> = {
  PARSING: 'badge-info',
  READY: 'badge-warning',
  IMPORTING: 'badge-info',
  CHECKING: 'badge-info',
  DONE: 'badge-success',
  FAILED: 'badge-danger',
};

const ACTION_BADGE: Record<string, string> = {
  import: 'badge-info',
  update: 'badge-warning',
  unchanged: 'badge-neutral',
  changed_locally: 'badge-neutral',
  problem: 'badge-danger',
};

/** "issue" or "article" (ojsImport.run.types), for an OJS object type. */
function objectType(t: (key: string) => string, type: string | null | undefined): string {
  // i18n: t = ojsImport
  return type === 'ISSUE' ? t('run.types.issue') : type === 'ARTICLE' ? t('run.types.article') : (type ?? '').toLowerCase();
}

export default function ImportsPage() {
  const { dateTime: when } = useDates();
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const t = useTranslations('ojsImport');
  const allowed = canEditJournal(user, id);

  const [runs, setRuns] = useState<ImportRunRow[]>([]);
  const [selected, setSelected] = useState<ImportRun | null>(null);
  const [loadState, setLoadState] = useState<LoadState>('loading');
  const [loadError, setLoadError] = useState('');

  const loadRuns = useCallback(async () => {
    try {
      const res = await ojsImportApi.list(id);
      setRuns(res.data);
      setLoadState('ready');
      return res.data;
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 403) setLoadState('forbidden');
      else if (status === 404) setLoadState('off');
      else {
        setLoadError(apiErrorMessage(err, t('page.loadFailed')));
        setLoadState('error');
      }
      return [];
    }
  }, [id, t]);

  const open = useCallback(
    async (runId: string) => {
      const res = await ojsImportApi.get(id, runId);
      setSelected(res.data);
    },
    [id],
  );

  useEffect(() => {
    if (!user) return;
    if (allowed) loadRuns();
    else setLoadState('forbidden');
  }, [user, allowed, loadRuns]);

  // Follow a run while the worker has it
  const working = selected ? isWorking(selected.status) : false;
  useEffect(() => {
    if (!selected || !working) return;
    const timer = setInterval(async () => {
      try {
        const res = await ojsImportApi.get(id, selected.id);
        setSelected(res.data);
        if (!isWorking(res.data.status)) loadRuns();
      } catch {
        // a missed poll is retried by the next one
      }
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [id, selected, working, loadRuns]);

  const backLink = (
    <Link href="/dashboard/journal-specs" className="btn-ghost inline-flex items-center gap-2 px-2 py-2 text-sm">
      <ArrowLeftIcon className="h-4 w-4" aria-hidden /> {t('page.back')}
    </Link>
  );

  if (loadState === 'loading') {
    return (
      <div className="page space-y-3" aria-busy="true" aria-label={t('page.loading')}>
        {[1, 2].map((i) => (
          <div key={i} className="card p-5"><div className="skeleton h-16 w-full rounded" /></div>
        ))}
      </div>
    );
  }

  if (loadState !== 'ready') {
    const title = loadState === 'forbidden' ? t('page.forbiddenTitle') : loadState === 'off' ? t('page.offTitle') : t('page.errorTitle');
    const text = loadState === 'forbidden' ? t('page.forbidden') : loadState === 'off' ? t('page.off') : loadError;
    return (
      <div className="page">
        {backLink}
        <div className="card mt-4 p-8 text-center">
          <p className="mb-1 font-medium text-text">{title}</p>
          <p role="alert" className="text-sm text-text-subtle">{text}</p>
          {loadState === 'error' && (
            <button type="button" onClick={() => { setLoadState('loading'); loadRuns(); }} className="btn-secondary mt-4 text-sm">
              {t('page.tryAgain')}
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="page">
      {backLink}
      <PageHeader
        className="mt-4 mb-6"
        title={t('page.title')}
        description={t('page.description')}
      />

      <div className="space-y-6">
        <UploadCard
          journalId={id}
          onUploaded={async (run) => {
            setSelected(run);
            await loadRuns();
          }}
        />

        <section aria-labelledby="runs-title" className="card p-6">
          <h2 id="runs-title" className="mb-3 font-semibold text-text">{t('page.runs')}</h2>
          {runs.length === 0 ? (
            <p className="text-sm text-text-muted">{t('page.noRuns')}</p>
          ) : (
            <ul className="divide-y divide-border">
              {runs.map((r) => (
                <li key={r.id}>
                  <button
                    type="button"
                    onClick={() => open(r.id)}
                    aria-current={selected?.id === r.id ? 'true' : undefined}
                    className="flex w-full flex-wrap items-center gap-3 py-3 text-left text-sm hover:bg-surface-hover"
                  >
                    <span className={`badge ${STATUS_BADGE[r.status]}`}>{t(`status.${r.status}`)}</span>
                    <span className="text-text">{when(r.created_at)}</span>
                    {r.ojs_version && <span className="text-text-muted">{t('page.ojsVersion', { version: r.ojs_version })}</span>}
                    <span className="text-text-muted">{r.summary.error ?? summaryLine(r.summary, t)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        {selected && (
          <RunDetail
            journalId={id}
            run={selected}
            onChange={async (run) => {
              setSelected(run);
              await loadRuns();
            }}
          />
        )}
      </div>
    </div>
  );
}

function UploadCard({ journalId, onUploaded }: { journalId: string; onUploaded: (run: ImportRun) => void }) {
  const t = useTranslations('ojsImport.upload');
  const [file, setFile] = useState<File | null>(null);
  const [baseUrl, setBaseUrl] = useState('');
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState('');

  const upload = async () => {
    if (!file) return;
    setError('');
    setProgress(0);
    try {
      const res = await ojsImportApi.upload(journalId, file, baseUrl, setProgress);
      setFile(null);
      onUploaded(res.data);
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      setError(
        status === 413
          ? t('tooLarge')
          : apiErrorMessage(err, t('failed')),
      );
    } finally {
      setProgress(null);
    }
  };

  return (
    <section aria-labelledby="upload-title" className="card space-y-4 p-6">
      <h2 id="upload-title" className="font-semibold text-text">{t('title')}</h2>
      <p className="text-sm text-text-muted">{t('intro')}</p>
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor="export-file" className="label-base">{t('file')}</label>
          <input
            id="export-file"
            type="file"
            accept=".xml,application/xml,text/xml"
            className="input-base w-full"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </div>
        <div>
          <label htmlFor="ojs-base-url" className="label-base">{t('baseUrl')}</label>
          <input
            id="ojs-base-url"
            type="url"
            className="input-base w-full font-mono"
            placeholder="https://old.example.org/index.php/journal"
            value={baseUrl}
            aria-describedby="ojs-base-url-help"
            onChange={(e) => setBaseUrl(e.target.value)}
          />
          <p id="ojs-base-url-help" className="mt-1 text-xs text-text-muted">{t('baseUrlHelp')}</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" className="btn-primary inline-flex items-center gap-2 text-sm" disabled={!file || progress !== null} onClick={upload}>
          <ArrowUpTrayIcon className="h-4 w-4" aria-hidden />
          {progress !== null ? t('uploading', { percent: Math.round(progress * 100) }) : t('submit')}
        </button>
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      </div>
    </section>
  );
}

function RunDetail({ journalId, run, onChange }: { journalId: string; run: ImportRun; onChange: (run: ImportRun) => void }) {
  const { dateTime: when } = useDates();
  const t = useTranslations('ojsImport');
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState('');
  const report = run.report ?? {};
  const rows = articleRows(report, t);
  const blocker = confirmBlocker(run, t);

  const confirm = async () => {
    setError('');
    setConfirming(true);
    try {
      onChange((await ojsImportApi.confirm(journalId, run.id)).data);
    } catch (err) {
      setError(apiErrorMessage(err, t('run.confirmFailed')));
    } finally {
      setConfirming(false);
    }
  };

  return (
    <section aria-labelledby="run-title" className="space-y-6">
      <div className="card space-y-3 p-6">
        <div className="flex flex-wrap items-center gap-3">
          <h2 id="run-title" className="font-semibold text-text">{t('run.title', { date: when(run.created_at) })}</h2>
          <span className={`badge ${STATUS_BADGE[run.status]}`} role="status" aria-live="polite">
            {t(`status.${run.status}`)}
            {isWorking(run.status) && '…'}
          </span>
          {run.ojs_version && <span className="text-sm text-text-muted">{t('page.ojsVersion', { version: run.ojs_version })}</span>}
        </div>

        {report.error && <p role="alert" className="text-sm text-danger">{report.error}</p>}
        {report.failure && (
          <p role="alert" className="text-sm text-danger">
            {report.failure.ojs_id
              ? t('run.stoppedAt', { type: objectType(t, report.failure.ojs_type), id: report.failure.ojs_id })
              : t('run.stopped')}
            {report.failure.stage === 'check' ? t('run.duringCheck') : ''}
            {t('run.stoppedRest', { error: report.failure.error })}
          </p>
        )}
        {report.summary && <p className="text-sm text-text">{summaryLine(report.summary, t)}</p>}
        {report.result && <p className="text-sm text-text">{t('run.result', { line: resultLine(report.result, t) })}</p>}

        {run.status === 'READY' && (
          <div className="flex flex-wrap items-center gap-3 pt-2">
            <button type="button" className="btn-primary text-sm" disabled={!canConfirm(run) || confirming} onClick={confirm}>
              {confirming ? t('run.confirming') : t('run.confirm')}
            </button>
            {blocker && <p className="text-sm text-danger">{blocker}</p>}
          </div>
        )}
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}

        {notImportedRows(report.not_imported, t).length > 0 && (
          <details className="text-sm">
            <summary className="cursor-pointer text-text-muted">{t('run.notImported')}</summary>
            <ul className="mt-2 list-disc pl-5 text-text-muted">
              {notImportedRows(report.not_imported, t).map((r) => (
                <li key={r.kind}>{t('run.notImportedRow', { label: r.label, count: r.count })}</li>
              ))}
            </ul>
          </details>
        )}
        {report.missing && report.missing.length > 0 && (
          <p className="text-sm text-text-muted">
            {t('run.missing', { items: report.missing.map((m) => `${objectType(t, m.ojs_type)} ${m.ojs_id}`).join(', ') })}
          </p>
        )}
      </div>

      {canEditFills(run) && <FillsCard journalId={journalId} run={run} rows={rows} onSaved={onChange} />}

      {report.check && <CheckCard journalId={journalId} run={run} />}

      {rows.length > 0 && <ReportTable rows={rows} />}
    </section>
  );
}

function ReportTable({ rows }: { rows: ArticleRow[] }) {
  const { dateTime: when } = useDates();
  const t = useTranslations('ojsImport');
  const [only, setOnly] = useState<'all' | 'attention'>('attention');
  const shown = only === 'all' ? rows : rows.filter((r) => r.problems.length || r.warnings.length || r.action !== 'import');
  return (
    <div className="card p-6">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h3 className="font-semibold text-text">{t('table.title', { count: rows.length })}</h3>
        <label className="flex items-center gap-2 text-sm text-text-muted">
          <input type="checkbox" checked={only === 'all'} onChange={(e) => setOnly(e.target.checked ? 'all' : 'attention')} />
          {t('table.showAll')}
        </label>
      </div>
      {shown.length === 0 ? (
        <p className="text-sm text-text-muted">{t('table.nothing')}</p>
      ) : (
        <ul className="divide-y divide-border">
          {shown.map((a) => (
            <li key={a.ojs_id} className="space-y-1 py-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className={`badge ${ACTION_BADGE[a.action]}`}>{t.has(`actionBadge.${a.action}`) ? t(`actionBadge.${a.action}`) : a.action}</span>
                <span className="font-medium text-text">{a.title ?? t('table.noTitle')}</span>
                <span className="text-text-muted">{t('table.where', { issue: a.issueLabel, id: a.ojs_id })}</span>
              </div>
              {a.doi && <p className="font-mono text-xs text-text-muted">{a.doi}</p>}
              {a.reason && <p className="text-text-muted">{a.reason}</p>}
              {a.changes && <p className="text-text-muted">{t('table.changes', { fields: a.changes.join(', ') })}</p>}
              {a.problems.map((p, i) => (
                <p key={`p${i}`} className="text-danger">{t('table.problem', { message: p.message })}</p>
              ))}
              {a.warnings.map((w, i) => (
                <p key={`w${i}`} className="text-warning">{w.message}</p>
              ))}
              {a.filled?.map((f, i) => (
                <p key={`f${i}`} className="text-success">
                  {t('table.filled', { field: f.field, value: Array.isArray(f.value) ? f.value.join(' · ') : String(f.value) })}
                  {f.source === 'default' ? t('table.journalDefault') : ''} · {when(f.at)}
                </p>
              ))}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function FillsCard({ journalId, run, rows, onSaved }: { journalId: string; run: ImportRun; rows: ArticleRow[]; onSaved: (run: ImportRun) => void }) {
  const t = useTranslations('ojsImport.fills');
  const [form, setForm] = useState<FillsForm>(() => fillsFrom(run.fills));
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');

  const save = async () => {
    setSaving(true);
    setMessage('');
    try {
      onSaved((await ojsImportApi.saveFills(journalId, run.id, fillsBody(form))).data);
    } catch (err) {
      setMessage(apiErrorMessage(err, t('saveFailed')));
    } finally {
      setSaving(false);
    }
  };

  const setDefault = (i: number, key: 'from_year' | 'to_year' | 'license_url', value: string) =>
    setForm((f) => ({ ...f, defaults: f.defaults.map((d, n) => (n === i ? { ...d, [key]: value } : d)) }));
  const setArticle = (i: number, patch: Partial<FillsForm['articles'][number]>) =>
    setForm((f) => ({ ...f, articles: f.articles.map((a, n) => (n === i ? { ...a, ...patch } : a)) }));

  return (
    <form
      aria-labelledby="fills-title"
      className="card space-y-5 p-6"
      onSubmit={(e) => { e.preventDefault(); save(); }}
    >
      <div>
        <h3 id="fills-title" className="font-semibold text-text">{t('title')}</h3>
        <p className="text-sm text-text-muted">{t('intro')}</p>
      </div>

      <fieldset className="space-y-3">
        <legend className="label-base">{t('byYear')}</legend>
        {form.defaults.map((d, i) => (
          <div key={i} className="grid gap-2 sm:grid-cols-[6rem_6rem_1fr_auto]">
            <input aria-label={t('fromYear')} className="input-base" inputMode="numeric" placeholder="2015" value={d.from_year} onChange={(e) => setDefault(i, 'from_year', e.target.value)} />
            <input aria-label={t('toYear')} className="input-base" inputMode="numeric" placeholder="2020" value={d.to_year} onChange={(e) => setDefault(i, 'to_year', e.target.value)} />
            <input aria-label={t('licenseUrl')} className="input-base font-mono" placeholder="https://creativecommons.org/licenses/by/4.0/" value={d.license_url} onChange={(e) => setDefault(i, 'license_url', e.target.value)} />
            <button type="button" className="btn-ghost text-sm" onClick={() => setForm((f) => ({ ...f, defaults: f.defaults.filter((_, n) => n !== i) }))}>{t('remove')}</button>
          </div>
        ))}
        <button type="button" className="btn-secondary text-sm" onClick={() => setForm((f) => ({ ...f, defaults: [...f.defaults, { from_year: '', to_year: '', license_url: '' }] }))}>
          {t('addRange')}
        </button>
      </fieldset>

      <fieldset className="space-y-4">
        <legend className="label-base">{t('perArticle')}</legend>
        {form.articles.map((a, i) => (
          <div key={i} className="space-y-2 rounded border border-border p-3">
            <div className="grid gap-2 sm:grid-cols-[12rem_1fr_1fr_auto]">
              <select aria-label={t('article')} className="input-base" value={a.ojs_id} onChange={(e) => setArticle(i, { ojs_id: e.target.value })}>
                <option value="">{t('chooseArticle')}</option>
                {rows.map((r) => (
                  <option key={r.ojs_id} value={r.ojs_id}>{t('articleOption', { id: r.ojs_id, title: (r.title ?? '').slice(0, 40) })}</option>
                ))}
              </select>
              <input aria-label={t('licenseUrl')} className="input-base font-mono" placeholder={t('licenseUrl')} value={a.license_url} onChange={(e) => setArticle(i, { license_url: e.target.value })} />
              <input aria-label={t('articleType')} className="input-base" placeholder={t('articleType')} value={a.article_type} onChange={(e) => setArticle(i, { article_type: e.target.value })} />
              <button type="button" className="btn-ghost text-sm" onClick={() => setForm((f) => ({ ...f, articles: f.articles.filter((_, n) => n !== i) }))}>{t('remove')}</button>
            </div>
            {a.splits.map((s, k) => (
              <div key={k} className="grid gap-2 sm:grid-cols-[6rem_1fr_1fr]">
                <input aria-label={t('authorPosition')} className="input-base" inputMode="numeric" placeholder={t('authorPlaceholder')} value={s.author} onChange={(e) => setArticle(i, { splits: a.splits.map((x, n) => (n === k ? { ...x, author: e.target.value } : x)) })} />
                <input aria-label={t('affiliationFrom')} className="input-base" placeholder={t('affiliationFromPlaceholder')} value={s.from} onChange={(e) => setArticle(i, { splits: a.splits.map((x, n) => (n === k ? { ...x, from: e.target.value } : x)) })} />
                <textarea aria-label={t('splitInto')} className="input-base" rows={2} placeholder={t('splitPlaceholder')} value={s.into} onChange={(e) => setArticle(i, { splits: a.splits.map((x, n) => (n === k ? { ...x, into: e.target.value } : x)) })} />
              </div>
            ))}
            <button type="button" className="btn-ghost text-sm" onClick={() => setArticle(i, { splits: [...a.splits, { author: '', from: '', into: '' }] })}>
              {t('split')}
            </button>
          </div>
        ))}
        <button type="button" className="btn-secondary text-sm" onClick={() => setForm((f) => ({ ...f, articles: [...f.articles, { ojs_id: '', license_url: '', article_type: '', splits: [] }] }))}>
          {t('addArticle')}
        </button>
      </fieldset>

      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" className="btn-primary text-sm" disabled={saving}>{saving ? t('saving') : t('save')}</button>
        {message && <p role="alert" className="text-sm text-danger">{message}</p>}
      </div>
    </form>
  );
}

function CheckCard({ journalId, run }: { journalId: string; run: ImportRun }) {
  const t = useTranslations('ojsImport');
  const check = run.report.check!;
  const dois = run.report.dois;
  const [sending, setSending] = useState(false);
  const [links, setLinks] = useState<DoiLinksResult | null>(null);
  const [linksError, setLinksError] = useState('');

  const updateLinks = async () => {
    setSending(true);
    setLinksError('');
    try {
      setLinks((await ojsImportApi.updateDoiLinks(journalId, run.id)).data);
    } catch (err) {
      setLinksError(apiErrorMessage(err, t('check.linksFailed')));
    } finally {
      setSending(false);
    }
  };
  return (
    <div className="card space-y-4 p-6">
      <div>
        <h3 className="font-semibold text-text">{t('check.title')}</h3>
        <p className="text-sm text-text">
          {t('check.summary', { checked: check.checked, differences: check.with_differences })}
        </p>
        {check.not_checked.length > 0 && (
          <p className="text-sm text-text-muted">
            {t('check.notChecked', { items: check.not_checked.map((n) => t('check.notCheckedItem', { id: n.ojs_id, reason: n.reason })).join(', ') })}
          </p>
        )}
      </div>
      {Object.entries(check.differences).map(([ojsId, diffs]) => (
        <div key={ojsId} className="text-sm">
          <p className="font-medium text-text">{t('check.ojs', { id: ojsId })}</p>
          <ul className="list-disc pl-5 text-danger">
            {diffs.map((d) => (
              <li key={d.field}>
                {t('check.difference', { field: d.field, expected: JSON.stringify(d.expected), found: JSON.stringify(d.found) })}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {run.status === 'DONE' && dois && dois.articles.length > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" className="btn-secondary text-sm" disabled={sending} onClick={updateLinks}>
            {sending ? t('check.sending') : t('check.updateLinks')}
          </button>
          <p className="text-sm text-text-muted">{t('check.linksHelp')}</p>
          {links && <p role="status" className="text-sm text-text">{doiLinksLine(links, t)}</p>}
          {links && links.other_prefix.length > 0 && (
            <p className="w-full text-sm text-warning">
              {t('check.otherPrefix', { dois: links.other_prefix.map((x) => x.doi).join(', ') })}
            </p>
          )}
          {linksError && <p role="alert" className="text-sm text-danger">{linksError}</p>}
        </div>
      )}
      {dois && dois.articles.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer font-medium text-text">{t('check.dois', { count: dois.articles.length })}</summary>
          <p className="mt-2 text-text-muted">{dois.note}</p>
          <ul className="mt-2 space-y-1">
            {dois.articles.map((d) => (
              <li key={d.ojs_id} className="font-mono text-xs text-text-muted">
                {d.doi} → {d.ojs_url}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
