'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { kbApi, KBDocumentRead } from '@/lib/api';
import { useDates } from '@/i18n/hooks';
import {
  ArrowUpTrayIcon,
  TrashIcon,
  DocumentTextIcon,
  CheckCircleIcon,
  ExclamationCircleIcon,
  ArrowPathIcon,
} from '@heroicons/react/24/outline';

export default function KnowledgeBaseUploader() {
  const { day: formatDate } = useDates();
  const t = useTranslations('kb');
  const [docs, setDocs] = useState<KBDocumentRead[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [isDragging, setIsDragging] = useState(false);
  const [error, setError] = useState('');
  const [successMsg, setSuccessMsg] = useState('');
  const [deleteConfirm, setDeleteConfirm] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const loadDocs = useCallback(async () => {
    try {
      const { data } = await kbApi.list();
      setDocs(data.items);
    } catch { /* silent */ }
    finally { setIsLoading(false); }
  }, []);

  useEffect(() => { loadDocs(); }, [loadDocs]);

  const handleUpload = async (file: File) => {
    const allowedExts = ['.pdf', '.docx', '.txt', '.md'];
    const ext = '.' + file.name.split('.').pop()?.toLowerCase();
    if (!allowedExts.includes(ext)) {
      setError(t('unsupported', { types: allowedExts.join(', ') }));
      return;
    }
    if (file.size > 20 * 1024 * 1024) {
      setError(t('tooLarge'));
      return;
    }

    setError('');
    setSuccessMsg('');
    setIsUploading(true);
    setUploadProgress(0);

    const interval = setInterval(() => {
      setUploadProgress((p) => Math.min(p + 12, 85));
    }, 300);

    try {
      const { data } = await kbApi.upload(file);
      clearInterval(interval);
      setUploadProgress(100);
      setSuccessMsg(t('indexed', { name: data.name, count: data.chunk_count }));
      setTimeout(() => {
        setIsUploading(false);
        setUploadProgress(0);
        setSuccessMsg('');
        loadDocs();
      }, 1500);
    } catch (err: unknown) {
      clearInterval(interval);
      setIsUploading(false);
      setUploadProgress(0);
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setError(detail || t('uploadFailed'));
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await kbApi.delete(id);
      setDeleteConfirm(null);
      setDocs((prev) => prev.filter((d) => d.id !== id));
    } catch { setError(t('deleteFailed')); }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-text">{t('title')}</h3>
          <p className="text-xs mt-0.5 text-text-muted">{t('intro')}</p>
        </div>
      </div>

      {/* Upload drop zone */}
      <div
        className={`upload-zone ${isDragging ? 'dragging' : ''} ${isUploading ? 'pointer-events-none' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setIsDragging(true); }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setIsDragging(false);
          const file = e.dataTransfer.files[0];
          if (file) handleUpload(file);
        }}
        onClick={() => !isUploading && fileInputRef.current?.click()}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept=".pdf,.docx,.txt,.md"
          onChange={(e) => { const f = e.target.files?.[0]; if (f) handleUpload(f); }}
          className="hidden"
        />

        {isUploading ? (
          <div className="flex flex-col items-center gap-3">
            <ArrowPathIcon className="w-7 h-7 animate-spin text-brand" />
            <div className="w-40 rounded-full h-1.5 bg-border">
              <div
                className="progress-fill"
                style={{ width: `${uploadProgress}%` }}
              />
            </div>
            {successMsg ? (
              <p className="text-xs text-success">{successMsg}</p>
            ) : (
              <p className="text-xs text-text-muted">{t('uploading')}</p>
            )}
          </div>
        ) : (
          <div className="flex flex-col items-center gap-2">
            <div className="w-10 h-10 rounded-md flex items-center justify-center bg-brand/10 border border-brand/30">
              <ArrowUpTrayIcon className="w-5 h-5 text-brand" />
            </div>
            <p className="text-sm text-text font-medium">
              {t.rich('drop', { browse: (c) => <span className="text-brand">{c}</span> })}
            </p>
            <p className="text-xs text-text-muted">{t('types')}</p>
          </div>
        )}
      </div>

      {/* Error / success messages */}
      {error && (
        <div className="flex items-center gap-2 px-3 py-2.5 rounded-md text-xs bg-danger/10 border border-danger/30 text-danger">
          <ExclamationCircleIcon className="w-4 h-4 flex-shrink-0" />
          {error}
        </div>
      )}

      {/* Document list */}
      {isLoading ? (
        <div className="space-y-2">
          {[1, 2].map((i) => <div key={i} className="skeleton h-12 rounded-md" />)}
        </div>
      ) : docs.length === 0 ? (
        <div className="text-center py-6 text-text-subtle">
          <DocumentTextIcon className="w-8 h-8 mx-auto mb-2" />
          <p className="text-sm">{t('empty')}</p>
        </div>
      ) : (
        <div className="space-y-2">
          {docs.map((doc) => (
            <div key={doc.id}
              className="flex items-center gap-3 px-3 py-2.5 rounded-md border bg-surface-sunken border-border">
              <DocumentTextIcon className="w-4 h-4 flex-shrink-0 text-brand" />
              <div className="flex-1 min-w-0">
                <p className="text-sm text-text truncate">{doc.name}</p>
                <p className="text-xs text-text-muted">
                  {t('chunks', { count: doc.chunk_count, date: formatDate(doc.created_at) })}
                </p>
              </div>
              <div className="flex items-center gap-1.5 flex-shrink-0">
                <CheckCircleIcon className="w-4 h-4 text-success" />
                {deleteConfirm === doc.id ? (
                  <>
                    <button
                      onClick={() => handleDelete(doc.id)}
                      className="text-xs px-2 py-1 rounded-md font-medium bg-danger/10 text-danger border border-danger/30">
                      {t('confirm')}
                    </button>
                    <button
                      onClick={() => setDeleteConfirm(null)}
                      className="text-xs px-2 py-1 rounded-md text-text-muted">
                      {t('cancel')}
                    </button>
                  </>
                ) : (
                  <button
                    onClick={() => setDeleteConfirm(doc.id)}
                    className="p-1 rounded-md transition-colors hover:bg-surface-hover"
                    title={t('delete')}>
                    <TrashIcon className="w-3.5 h-3.5 text-danger" />
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
