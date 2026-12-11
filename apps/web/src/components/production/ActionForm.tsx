'use client';

/** One production action: an optional note and an optional file, then submit (task T6). */
import { useId, useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { apiErrorMessage } from '@/lib/api';

interface Props {
  title: string;
  description?: string;
  submitLabel: string;
  busyLabel: string;
  failure: string;
  note?: { label: string; required: boolean };
  file?: { label: string; required: boolean; accept: string };
  secondary?: boolean;
  onSubmit: (note: string, file: File | null) => Promise<unknown>;
  onDone: () => void;
}

export default function ActionForm({
  title, description, submitLabel, busyLabel, failure, note, file, secondary, onSubmit, onDone,
}: Props) {
  const t = useTranslations('production');
  const id = useId();
  const fileInput = useRef<HTMLInputElement>(null);
  const [text, setText] = useState('');
  const [chosen, setChosen] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ready = (!note?.required || text.trim() !== '') && (!file?.required || chosen !== null);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await onSubmit(text.trim(), chosen);
      setText('');
      setChosen(null);
      if (fileInput.current) fileInput.current.value = '';
      onDone();
    } catch (err) {
      setError(apiErrorMessage(err, failure));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="card space-y-3 p-5" aria-labelledby={`${id}-title`} onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <h3 id={`${id}-title`} className="font-medium">{title}</h3>
      {description && <p className="text-sm text-text-muted">{description}</p>}
      {note && (
        <div>
          <label htmlFor={`${id}-note`} className="label-base">
            {note.label}{!note.required && <span className="text-text-muted">{t('optional')}</span>}
          </label>
          <textarea id={`${id}-note`} className="input-base w-full font-sans" rows={3} value={text}
            onChange={(e) => setText(e.target.value)} required={note.required} />
        </div>
      )}
      {file && (
        <div>
          <label htmlFor={`${id}-file`} className="label-base">
            {file.label}{!file.required && <span className="text-text-muted">{t('optional')}</span>}
          </label>
          <input id={`${id}-file`} ref={fileInput} type="file" accept={file.accept} className="text-sm"
            onChange={(e) => setChosen(e.target.files?.[0] ?? null)} required={file.required} />
        </div>
      )}
      <button type="submit" className={secondary ? 'btn-secondary' : 'btn-primary'} disabled={busy || !ready}>
        {busy ? busyLabel : submitLabel}
      </button>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </form>
  );
}
