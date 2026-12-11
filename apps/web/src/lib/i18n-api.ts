/** Language packs (tasks/web-i18n L3, L4): the installed list, and the super admin's install and remove. */
import { api } from './api';

export interface PackSummary {
  locale: string;
  name: string;
  version: string;
  translated: number;
  total: number;
  coverage: number;
}

export interface InstalledPack extends PackSummary {
  installed_by: string | null;
  installed_at: string;
}

export interface InstallResult extends InstalledPack {
  dropped: string[];
}

export const i18nApi = {
  packs: () => api.get<PackSummary[]>('/i18n/packs'),
  installed: () => api.get<InstalledPack[]>('/admin/language-packs'),
  /** The pack file's text as the body; the API checks it (422 lists every problem). */
  install: (text: string) =>
    api.post<InstallResult>('/admin/language-packs', text, { headers: { 'Content-Type': 'application/json' } }),
  remove: (locale: string) => api.delete(`/admin/language-packs/${encodeURIComponent(locale)}`),
};
