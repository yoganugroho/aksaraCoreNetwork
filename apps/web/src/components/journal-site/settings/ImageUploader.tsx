'use client';

/* eslint-disable @next/next/no-img-element -- preview of an API-served image */
import { useId, useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage, journalSiteApi, type AssetKind, type SiteAsset } from '@/lib/api';
import ImageTips from '../ImageTips';
import { assetSrc } from '../links';

/** Upload, replace or remove one branding image (logo or cover). */
export default function ImageUploader({
  journalId,
  kind,
  label,
  help,
  asset,
  canEdit,
  onChange,
}: {
  journalId: string;
  kind: Extract<AssetKind, 'LOGO' | 'COVER'>;
  label: string;
  help: string;
  asset: SiteAsset | null;
  canEdit: boolean;
  onChange: (asset: SiteAsset | null) => void;
}) {
  const t = useTranslations('siteSettings');
  const inputId = useId();
  const input = useRef<HTMLInputElement>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState('');

  const upload = async (file: File) => {
    setError('');
    setProgress(0);
    try {
      const res = await journalSiteApi.upload(journalId, kind, file, setProgress);
      onChange(res.data);
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      setError(status === 413 ? t('image.tooLarge') : status === 415 ? t('image.wrongType') : apiErrorMessage(err, t('uploadFailed')));
    } finally {
      setProgress(null);
      if (input.current) input.current.value = '';
    }
  };

  const remove = async () => {
    if (!asset) return;
    setError('');
    try {
      await journalSiteApi.removeAsset(journalId, asset.id);
      onChange(null);
    } catch (err) {
      setError(apiErrorMessage(err, t('image.removeFailed')));
    }
  };

  return (
    <div>
      <label htmlFor={inputId} className="label-base">{label}</label>
      <p id={`${inputId}-help`} className="text-xs text-text-muted">{help}</p>
      <div className="mt-2 flex flex-wrap items-center gap-4">
        <div
          className={`flex items-center justify-center overflow-hidden rounded-md border border-dashed border-border bg-surface-sunken ${
            kind === 'COVER' ? 'h-24 w-40' : 'h-16 w-32'
          }`}
        >
          {asset ? (
            <img
              src={assetSrc(asset.url)}
              width={asset.width}
              height={asset.height}
              alt={t('image.current', { label })}
              className={`h-full w-full ${kind === 'COVER' ? 'object-cover' : 'logo-plate object-contain p-1'}`}
            />
          ) : (
            <span className="text-xs text-text-subtle">{t('image.none')}</span>
          )}
        </div>
        {canEdit && (
          <div className="flex flex-wrap items-center gap-2">
            <input
              ref={input}
              id={inputId}
              type="file"
              accept="image/png,image/jpeg,image/webp"
              aria-describedby={`${inputId}-help${error ? ` ${inputId}-error` : ''}`}
              onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])}
              disabled={progress !== null}
              className="block text-sm text-text-muted file:mr-3 file:rounded-md file:border file:border-border file:bg-surface file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-text hover:file:bg-surface-hover"
            />
            {asset && progress === null && (
              <button type="button" onClick={remove} className="btn-ghost text-sm text-danger">
                {t('remove')}
              </button>
            )}
          </div>
        )}
      </div>
      {progress !== null && (
        <div className="mt-2 max-w-xs" role="status" aria-label={t('image.uploading', { progress })}>
          <div className="progress-bar"><div className="progress-fill" style={{ width: `${progress}%` }} /></div>
        </div>
      )}
      {error && (
        <p id={`${inputId}-error`} role="alert" className="mt-2 text-sm text-danger">{error}</p>
      )}
      {canEdit && <ImageTips kind={kind} />}
    </div>
  );
}
