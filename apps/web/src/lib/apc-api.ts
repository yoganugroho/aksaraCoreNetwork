/** The APC settings API calls; types and helpers are in apc.ts. */
import { api } from './api';
import type { ApcSettings } from './apc';

export const apcApi = {
  settings: (journalId: string) => api.get<ApcSettings>(`/journals/${journalId}/apc-settings`),
  save: (journalId: string, body: ApcSettings) =>
    api.put<ApcSettings>(`/journals/${journalId}/apc-settings`, body),
};
