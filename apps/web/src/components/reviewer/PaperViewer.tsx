'use client';

/**
 * The review copy, shown beside the form (SPEC-peer-review R4). Fetched as a
 * blob through a short-lived download link and shown from a `blob:` URL, so
 * the browser's PDF viewer works without the file ever having a public URL.
 */
import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import type { ReviewerFile } from '@/lib/reviewer';
import { reviewerApi } from '@/lib/reviewer-api';

export default function PaperViewer({ file }: { file: ReviewerFile | null }) {
  const t = useTranslations('reviews.paper');
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const fileId = file?.id;

  useEffect(() => {
    if (!fileId) return;
    let objectUrl: string | null = null;
    let live = true;
    reviewerApi.fileBlob(fileId)
      .then((blob) => {
        if (!live) return;
        objectUrl = URL.createObjectURL(new Blob([blob], { type: 'application/pdf' }));
        setUrl(objectUrl);
      })
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [fileId]);

  if (!file) {
    return <p className="notice notice-info text-sm">{t('notReady')}</p>;
  }
  if (failed) {
    return <p role="alert" className="notice notice-danger text-sm">{t('loadFailed')}</p>;
  }
  if (!url) {
    return <div aria-busy="true" className="skeleton h-[70vh] w-full rounded" />;
  }
  return (
    <div className="space-y-2">
      <iframe src={url} title={t('frameTitle')} className="h-[75vh] w-full rounded border border-border bg-surface" />
      <a href={url} download={file.filename} className="link text-sm">{t('download', { filename: file.filename })}</a>
    </div>
  );
}
