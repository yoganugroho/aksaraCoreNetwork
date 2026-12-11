/** The OJS import API calls (tasks/ojs-import OI9); types and helpers are in ojs-import.ts. */
import { api } from './api';
import type { DoiLinksResult, FillsBody, ImportRun, ImportRunRow } from './ojs-import';

const base = (journalId: string) => `/journals/${journalId}/imports`;

export const ojsImportApi = {
  list: (journalId: string) => api.get<ImportRunRow[]>(base(journalId)),
  get: (journalId: string, runId: string) => api.get<ImportRun>(`${base(journalId)}/${runId}`),

  /** The export goes as the request body (not a form), so the API can stream it to storage. */
  upload: (journalId: string, file: File, ojsBaseUrl: string, onProgress?: (fraction: number) => void) =>
    api.post<ImportRun>(base(journalId), file, {
      headers: { 'Content-Type': 'application/xml' },
      params: ojsBaseUrl.trim() ? { ojs_base_url: ojsBaseUrl.trim() } : undefined,
      onUploadProgress: (e) => onProgress?.(e.total ? e.loaded / e.total : 0),
    }),

  saveFills: (journalId: string, runId: string, body: FillsBody) =>
    api.put<ImportRun>(`${base(journalId)}/${runId}/fills`, body),
  confirm: (journalId: string, runId: string) => api.post<ImportRun>(`${base(journalId)}/${runId}/confirm`),
  /** One Crossref deposit per imported DOI, with the new page (indexing X16). */
  updateDoiLinks: (journalId: string, runId: string) =>
    api.post<DoiLinksResult>(`${base(journalId)}/${runId}/update-doi-links`),
};
