'use client';

/**
 * Past issues from a CSV or XLSX sheet, one row per article: check the
 * sheet, then import it all at once. Issues are created already published
 * with the sheet's dates; PDFs are added afterwards on each issue's page.
 */
import { useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useParams } from 'next/navigation';
import { ArrowDownTrayIcon, ArrowUpTrayIcon } from '@heroicons/react/24/outline';
import PageHeader from '@/components/PageHeader';
import { apiErrorMessage } from '@/lib/api';
import { issueLabel } from '@/lib/publishing';
import { type SheetPreview, type SheetRowError, previewTotals, refusedRows } from '@/lib/sheet-import';
import { sheetImportApi } from '@/lib/sheet-import-api';

export default function SheetImportPage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations('publishing');
  const ts = useTranslations('publishing.sheetImport');
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<SheetPreview | null>(null);
  const [rowErrors, setRowErrors] = useState<SheetRowError[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string[] | null>(null);

  const choose = (f: File | null) => {
    setFile(f);
    setPreview(null);
    setRowErrors([]);
    setError(null);
    setDone(null);
  };

  const check = async () => {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const r = await sheetImportApi.preview(id, file);
      setPreview(r.data);
      setRowErrors(r.data.errors);
    } catch (err) {
      setError(apiErrorMessage(err, ts('checkFailed'), t('denied')));
    } finally {
      setBusy(false);
    }
  };

  const run = async () => {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const r = await sheetImportApi.run(id, file);
      setDone(r.data.issue_ids);
    } catch (err) {
      setRowErrors(refusedRows(err));
      setError(apiErrorMessage(err, ts('importFailed'), t('denied')));
    } finally {
      setBusy(false);
    }
  };

  const totals = preview && previewTotals(preview);

  return (
    <div className="page">
      <PageHeader
        className="mb-6"
        eyebrow={<Link href={`/dashboard/journals/${id}/issues`} className="hover:underline">{t('issuePage.back')}</Link>}
        title={ts('title')}
        description={ts('description')}
      />

      <div className="space-y-8">
        <section aria-labelledby="sheet-file" className="card space-y-4 p-6">
          <h2 id="sheet-file" className="font-semibold text-text">{ts('fileHeading')}</h2>
          <p className="text-sm text-text-muted">{ts('intro')}</p>
          <a href={sheetImportApi.templateUrl} className="link inline-flex items-center gap-2 text-sm font-medium">
            <ArrowDownTrayIcon className="h-4 w-4" aria-hidden />
            {ts('template')}
          </a>
          <div>
            <label htmlFor="sheet" className="label-base">{ts('file')}</label>
            <input
              id="sheet"
              type="file"
              accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              className="input-base w-full"
              onChange={(e) => choose(e.target.files?.[0] ?? null)}
            />
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" className="btn-primary inline-flex items-center gap-2 text-sm" disabled={!file || busy} onClick={check}>
              <ArrowUpTrayIcon className="h-4 w-4" aria-hidden />
              {busy && !preview ? ts('checking') : ts('check')}
            </button>
          </div>
          {error && <p role="alert" className="notice notice-danger">{error}</p>}
        </section>

        {rowErrors.length > 0 && (
          <section aria-labelledby="sheet-errors" className="card space-y-3 p-6">
            <h2 id="sheet-errors" className="font-semibold text-danger">{ts('errorsHeading', { count: rowErrors.length })}</h2>
            <p className="text-sm text-text-muted">{ts('errorsIntro')}</p>
            <ul className="space-y-1 text-sm">
              {rowErrors.map((e, i) => (
                <li key={i}>
                  <span className="font-mono">{e.column ? ts('rowColumn', { row: e.row, column: e.column }) : ts('row', { row: e.row })}</span>
                  {' '}{e.message}
                </li>
              ))}
            </ul>
          </section>
        )}

        {preview && totals && !done && (
          <section aria-labelledby="sheet-preview" className="card overflow-hidden">
            <div className="space-y-3 p-6">
              <h2 id="sheet-preview" className="font-semibold text-text">{ts('previewHeading')}</h2>
              <p className="text-sm text-text-muted">
                {ts('summary', { articles: totals.articles, newIssues: totals.newIssues, existingIssues: totals.existingIssues })}
              </p>
              {preview.issues.length > 0 && (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="text-left text-text-muted">
                        <th className="p-2 font-medium">{t('issues.issueColumn')}</th>
                        <th className="p-2 font-medium">{ts('articlesColumn')}</th>
                        <th className="p-2 font-medium">{ts('whatColumn')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.issues.map((i) => (
                        <tr key={i.row} className="border-t border-border">
                          <td className="p-2">{issueLabel(i, t)}</td>
                          <td className="p-2">{i.articles}</td>
                          <td className="p-2 text-text-muted">{i.issue_id ? ts('addsTo') : ts('creates')}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-border-subtle bg-surface-sunken px-6 py-4">
              <button type="button" className="btn-primary" disabled={busy || rowErrors.length > 0 || totals.articles === 0} onClick={run}>
                {busy ? ts('importing') : ts('import', { count: totals.articles })}
              </button>
              {rowErrors.length > 0 && <p className="text-sm text-text-muted">{ts('fixFirst')}</p>}
            </div>
          </section>
        )}

        {done && preview && (
          <section aria-labelledby="sheet-done" className="card space-y-3 p-6">
            <h2 id="sheet-done" className="font-semibold text-text">{ts('doneHeading')}</h2>
            <p className="text-sm text-text-muted">{ts('doneIntro')}</p>
            <ul className="list-disc space-y-1 pl-5 text-sm">
              {done.map((issueId, n) => (
                <li key={issueId}>
                  <Link className="link" href={`/dashboard/journals/${id}/issues/${issueId}`}>
                    {preview.issues[n] ? issueLabel(preview.issues[n], t) : issueId}
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}
