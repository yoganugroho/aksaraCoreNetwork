'use client';

/** Files (R2): the components the blind mode asks for, and supplements. */
import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';
import { type Component, type DraftFile, requiredComponents } from '@/lib/submissions';
import { submissionsApi } from '@/lib/submissions-api';
import type { StepProps } from './SubmissionWizard';

const ACCEPT_SUBMISSION = '.pdf,.docx';
const ACCEPT_PDF = '.pdf';
const ACCEPT_SUPPLEMENT = '.pdf,.docx,.xlsx,.csv,.png,.jpg,.jpeg,.zip';

export default function FilesStep({ draft, reload, locked }: StepProps) {
  const t = useTranslations('submissions');
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const components: Component[] = [
    ...requiredComponents(draft.journal.blind_mode),
    ...(draft.version_number > 1 ? (['RESPONSE_TO_REVIEWERS'] as Component[]) : []),
  ];

  const upload = async (file: File, stage: 'SUBMISSION' | 'SUPPLEMENT', component: Component | null) => {
    setBusy(component ?? 'SUPPLEMENT');
    setError(null);
    try {
      await submissionsApi.upload(draft.id, file, stage, component);
      await reload();
    } catch (err) {
      setError(apiErrorMessage(err, t('files.uploadFailed')));
    } finally {
      setBusy(null);
    }
  };

  const remove = async (f: DraftFile) => {
    setError(null);
    try {
      await submissionsApi.removeFile(draft.id, f.id);
      await reload();
    } catch (err) {
      setError(apiErrorMessage(err, t('files.removeFailed')));
    }
  };

  const fileList = (files: DraftFile[]) => (
    <ul className="mt-2 space-y-1">
      {files.map((f) => (
        <li key={f.id} className="flex items-center justify-between gap-3 text-sm">
          <span>
            {f.original_filename}
            {f.media_type === 'application/pdf' && <span className="badge badge-neutral ml-2">PDF</span>}
          </span>
          {!locked && (
            <button type="button" className="btn-ghost text-sm" onClick={() => remove(f)}>
              {t.rich('files.remove', { name: f.original_filename, file: (chunks) => <span className="sr-only">{chunks}</span> })}
            </button>
          )}
        </li>
      ))}
    </ul>
  );

  const input = (
    id: string,
    accept: string,
    onPick: (file: File) => void,
  ) => (
    <input
      id={id}
      type="file"
      accept={accept}
      disabled={locked || busy !== null}
      className="mt-2 block text-sm"
      onChange={(e) => {
        const file = e.target.files?.[0];
        e.target.value = '';
        if (file) onPick(file);
      }}
    />
  );

  return (
    <div className="space-y-6">
      {draft.journal.blind_mode === 'DOUBLE_BLIND' && (
        <p className="notice notice-info text-sm">
          {t('files.doubleBlind')}
        </p>
      )}

      {components.map((component) => {
        const files = draft.files.filter((f) => f.stage === 'SUBMISSION' && f.component === component);
        const id = `upload-${component}`;
        return (
          <div key={component}>
            <label htmlFor={id} className="label-base">
              {t(`components.${component}`)}
              {component !== 'RESPONSE_TO_REVIEWERS' && <span className="text-danger"> *</span>}
            </label>
            <p className="text-xs text-text-muted">{t(`files.hint.${component}`)}</p>
            {fileList(files)}
            {input(
              id,
              component === 'MANUSCRIPT' || component === 'TITLE_PAGE' ? ACCEPT_SUBMISSION : ACCEPT_PDF,
              (file) => upload(file, 'SUBMISSION', component),
            )}
            {busy === component && <p className="text-xs text-text-muted">{t('files.uploading')}</p>}
          </div>
        );
      })}

      <div>
        <label htmlFor="upload-supplement" className="label-base">{t('files.supplements')}</label>
        <p className="text-xs text-text-muted">{t('files.supplementsHint')}</p>
        {fileList(draft.files.filter((f) => f.stage === 'SUPPLEMENT'))}
        {input('upload-supplement', ACCEPT_SUPPLEMENT, (file) => upload(file, 'SUPPLEMENT', null))}
        {busy === 'SUPPLEMENT' && <p className="text-xs text-text-muted">{t('files.uploading')}</p>}
      </div>

      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </div>
  );
}
