'use client';

/**
 * Whether this instance is a public demo, for client components (the login
 * page, the BYOK screens, the dashboard banner). A plain effect like
 * OrcidButton's, no provider. Until it answers, and on any error, there is
 * no demo UI.
 */
import { useEffect, useState } from 'react';
import { demoApi } from '@/lib/api';
import { DEMO_DISABLED, type DemoStatus } from '@/lib/demo';

export function useDemoStatus(): DemoStatus {
  const [status, setStatus] = useState<DemoStatus>(DEMO_DISABLED);
  useEffect(() => {
    let live = true;
    demoApi
      .status()
      .then(({ data }) => {
        if (live && data.enabled) setStatus(data);
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, []);
  return status;
}
