'use client';

/**
 * An affiliation name with ROR suggestions (decision 3). Typing looks the
 * name up through the API after a short pause; picking a result fills the
 * name and its ROR id. Free text always works: if ROR finds nothing or is
 * unreachable, the list just doesn't open.
 */
import { useEffect, useId, useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { type RorOrganization, rorLabel, rorQuery } from '@/lib/submissions';
import { submissionsApi } from '@/lib/submissions-api';

const DEBOUNCE_MS = 300;

interface Props {
  label: string;
  value: string;
  disabled?: boolean;
  onChange: (name: string) => void;
  onPick: (org: RorOrganization) => void;
}

export default function AffiliationInput({ label, value, disabled, onChange, onPick }: Props) {
  const t = useTranslations('submissions.affiliation');
  const listId = useId();
  const [results, setResults] = useState<RorOrganization[]>([]);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  // Only text the author typed is looked up, not a name filled by a pick.
  const typed = useRef(false);

  useEffect(() => {
    if (!typed.current) return;
    const q = rorQuery(value);
    if (!q) {
      setResults([]);
      return;
    }
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const { data } = await submissionsApi.rorSearch(q, controller.signal);
        setResults(data);
        setActive(-1);
        setOpen(data.length > 0);
      } catch {
        if (!controller.signal.aborted) setResults([]);
      }
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [value]);

  const pick = (org: RorOrganization) => {
    typed.current = false;
    onPick(org);
    setOpen(false);
    setResults([]);
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (!open || !results.length) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActive((a) => (a + 1) % results.length);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActive((a) => (a <= 0 ? results.length - 1 : a - 1));
    } else if (e.key === 'Enter' && active >= 0) {
      e.preventDefault();
      pick(results[active]);
    } else if (e.key === 'Escape') {
      setOpen(false);
    }
  };

  const expanded = open && results.length > 0;
  return (
    <div className="relative">
      <input
        role="combobox"
        aria-label={label}
        aria-autocomplete="list"
        aria-expanded={expanded}
        aria-controls={listId}
        aria-activedescendant={expanded && active >= 0 ? `${listId}-${active}` : undefined}
        className="input-base w-full"
        value={value}
        placeholder={t('placeholder')}
        disabled={disabled}
        autoComplete="off"
        onChange={(e) => {
          typed.current = true;
          onChange(e.target.value);
        }}
        onKeyDown={onKeyDown}
        onFocus={() => setOpen(results.length > 0)}
        onBlur={() => setOpen(false)}
      />
      {expanded && (
        <ul
          id={listId}
          role="listbox"
          aria-label={t('matching', { label: label.toLowerCase() })}
          className="absolute z-10 mt-1 max-h-64 w-full overflow-auto rounded border border-border bg-surface shadow-[var(--shadow-overlay)]"
        >
          {results.map((org, k) => (
            <li
              key={org.id}
              id={`${listId}-${k}`}
              role="option"
              aria-selected={k === active}
              className={`cursor-pointer px-3 py-2 text-sm ${k === active ? 'bg-surface-hover' : ''}`}
              // mousedown, not click: it fires before the input's blur closes the list
              onMouseDown={(e) => {
                e.preventDefault();
                pick(org);
              }}
              onMouseEnter={() => setActive(k)}
            >
              {rorLabel(org)}
              <span className="ml-2 text-xs text-text-muted">{t('ror', { id: org.id })}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
