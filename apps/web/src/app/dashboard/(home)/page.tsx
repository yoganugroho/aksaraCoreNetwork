'use client';

import PageHeader from '@/components/PageHeader';
import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useFormatter, useTranslations } from 'next-intl';
import { manuscriptsApi, ManuscriptRead, ManuscriptStatus } from '@/lib/api';
import {
  ArrowUpTrayIcon,
  DocumentTextIcon,
  CheckCircleIcon,
  ExclamationCircleIcon,
  ArrowPathIcon,
} from '@heroicons/react/24/outline';

// Labels are manuscripts.list.status.<STATUS> in messages/en.json
const statusConfig: Record<ManuscriptStatus, { icon: React.ElementType; className: string }> = {
  UPLOADED:   { icon: ArrowUpTrayIcon,      className: 'badge-info' },
  PROCESSING: { icon: ArrowPathIcon,        className: 'badge-warning' },
  REVIEWED:   { icon: CheckCircleIcon,      className: 'badge-success' },
  FAILED:     { icon: ExclamationCircleIcon, className: 'badge-danger' },
};

export default function DashboardPage() {
  const t = useTranslations('manuscripts.list');
  const format = useFormatter();
  const formatBytes = (bytes?: number) => {
    if (!bytes) return '—';
    if (bytes < 1024) return format.number(bytes, { style: 'unit', unit: 'byte' });
    if (bytes < 1024 * 1024) return format.number(bytes / 1024, { style: 'unit', unit: 'kilobyte', maximumFractionDigits: 1 });
    return format.number(bytes / (1024 * 1024), { style: 'unit', unit: 'megabyte', maximumFractionDigits: 1 });
  };
  const formatDate = (iso: string) => format.dateTime(new Date(iso), { month: 'short', day: 'numeric', year: 'numeric' });
  const [manuscripts, setManuscripts] = useState<ManuscriptRead[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [isDragging, setIsDragging] = useState(false);
  const [error, setError] = useState('');
  const fileInputRef = useRef<HTMLInputElement>(null);

  const loadManuscripts = useCallback(async () => {
    try {
      const { data } = await manuscriptsApi.list();
      setManuscripts(data.items);
    } catch {
      // Silently fail — user may have no manuscripts yet
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    loadManuscripts();
  }, [loadManuscripts]);

  const handleUpload = async (file: File) => {
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      setError(t('pdfOnly'));
      return;
    }
    if (file.size > 50 * 1024 * 1024) {
      setError(t('tooBig'));
      return;
    }

    setError('');
    setIsUploading(true);
    setUploadProgress(0);

    // Simulate progress for UX
    const interval = setInterval(() => {
      setUploadProgress((p) => Math.min(p + 15, 85));
    }, 200);

    try {
      const { data } = await manuscriptsApi.upload(file);
      clearInterval(interval);
      setUploadProgress(100);
      setTimeout(() => {
        setIsUploading(false);
        setUploadProgress(0);
        setManuscripts((prev) => [data, ...prev]);
      }, 500);
    } catch (err: unknown) {
      clearInterval(interval);
      setIsUploading(false);
      setUploadProgress(0);
      const detail = (err as { response?: { data?: { detail?: { detail?: string } | string } } })
        ?.response?.data?.detail;
      setError(typeof detail === 'object' ? detail?.detail || t('uploadFailed') : detail || t('uploadFailed'));
    }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    const file = e.dataTransfer.files[0];
    if (file) handleUpload(file);
  };

  const handleFileInput = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) handleUpload(file);
  };

  return (
    <div className="page">
      <PageHeader
        eyebrow={t('eyebrow')}
        title={t('title')}
        description={t('description')}
        actions={
          <Link href="/dashboard/submit" className="btn-secondary text-sm">
            {t('submit')}
          </Link>
        }
      />

      {/* Upload */}
      <div
        role="button"
        tabIndex={0}
        aria-label={t('uploadLabel')}
        className={`upload-zone mb-6 ${isDragging ? 'dragging' : ''} ${isUploading ? 'pointer-events-none' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setIsDragging(true); }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
        onClick={() => !isUploading && fileInputRef.current?.click()}
        onKeyDown={(e) => {
          if ((e.key === 'Enter' || e.key === ' ') && !isUploading) {
            e.preventDefault();
            fileInputRef.current?.click();
          }
        }}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept=".pdf"
          onChange={handleFileInput}
          className="hidden"
          id="file-upload"
        />

        {isUploading ? (
          <div role="status" className="flex flex-col items-center gap-3">
            <div className="w-48">
              <div className="progress-bar">
                <div className="progress-fill" style={{ width: `${uploadProgress}%` }} />
              </div>
            </div>
            <p className="text-sm text-text-muted">{t('uploading')}</p>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-2">
            <ArrowUpTrayIcon className="w-6 h-6 text-text-muted" aria-hidden />
            <p className="font-medium text-text">
              {t.rich('drop', { browse: (chunks) => <span className="text-brand underline underline-offset-4">{chunks}</span> })}
            </p>
            <p className="text-sm text-text-muted">{t('limits')}</p>
          </div>
        )}
      </div>

      {error && (
        <div role="alert" className="notice notice-danger mb-6">
          <ExclamationCircleIcon className="w-4 h-4 mt-0.5 flex-shrink-0" aria-hidden />
          {error}
        </div>
      )}

      {/* List */}
      {isLoading ? (
        <div className="card divide-y divide-border-subtle">
          {[1, 2, 3].map((i) => (
            <div key={i} className="p-4 space-y-2">
              <div className="skeleton h-4 w-2/3 rounded" />
              <div className="skeleton h-3 w-1/3 rounded" />
            </div>
          ))}
        </div>
      ) : manuscripts.length === 0 ? (
        <div className="card p-10 text-center">
          <DocumentTextIcon className="w-10 h-10 mx-auto mb-3 text-text-subtle" aria-hidden />
          <p className="font-medium text-text mb-1">{t('empty')}</p>
          <p className="text-sm text-text-muted">{t('emptyHelp')}</p>
        </div>
      ) : (
        <ul className="stagger-children card divide-y divide-border-subtle overflow-hidden">
          {manuscripts.map((m) => {
            const cfg = statusConfig[m.status];
            const StatusIcon = cfg.icon;
            return (
              <li key={m.id}>
                <Link
                  href={`/dashboard/manuscripts/${m.id}`}
                  className="flex items-center gap-4 px-4 py-3 transition-colors hover:bg-surface-hover"
                >
                  <div className="flex-1 min-w-0">
                    <p className="font-medium text-text truncate">
                      {m.title || m.original_filename}
                    </p>
                    <p className="text-xs mt-0.5 text-text-muted tabular-nums">
                      {formatDate(m.created_at)} · {formatBytes(m.file_size_bytes)}
                      {m.status === 'UPLOADED' && t('ready')}
                    </p>
                  </div>
                  <span className={`badge ${cfg.className}`}>
                    <StatusIcon
                      className={`w-3.5 h-3.5 ${m.status === 'PROCESSING' ? 'animate-spin' : ''}`}
                      aria-hidden
                    />
                    {t(`status.${m.status}`)}
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
