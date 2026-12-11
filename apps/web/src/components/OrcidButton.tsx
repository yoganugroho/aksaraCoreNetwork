'use client';

import { useEffect, useState } from 'react';
import { API_URL, orcidApi } from '@/lib/api';
import { orcidStartUrl } from '@/lib/orcid';

/** Starts linking an ORCID iD; renders nothing while the feature is off. */
export default function OrcidButton({
  label,
  className = 'btn-secondary w-full',
}: {
  label: string;
  className?: string;
}) {
  const [enabled, setEnabled] = useState(false);

  useEffect(() => {
    let live = true;
    orcidApi
      .enabled()
      .then(({ data }) => live && setEnabled(data.enabled))
      .catch(() => live && setEnabled(false));
    return () => {
      live = false;
    };
  }, []);

  if (!enabled) return null;
  return (
    <a href={orcidStartUrl(API_URL)} className={className}>
      {label}
    </a>
  );
}
