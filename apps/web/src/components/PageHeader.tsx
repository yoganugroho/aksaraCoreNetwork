import type { ReactNode } from 'react';

/** Standard dashboard page heading: optional eyebrow, serif title, lede and actions. */
export default function PageHeader({
  title,
  description,
  eyebrow,
  actions,
  className = 'mb-6',
}: {
  title: ReactNode;
  description?: ReactNode;
  eyebrow?: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <div className={`flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between ${className}`}>
      <div className="min-w-0">
        {eyebrow && (
          <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-text-subtle">{eyebrow}</p>
        )}
        <h1 className="font-display text-2xl font-semibold text-text sm:text-3xl">{title}</h1>
        {description && <p className="mt-1 max-w-prose text-sm text-text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}
