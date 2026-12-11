/** Past issues from a sheet: the API calls; types and helpers are in sheet-import.ts. */
import { API_URL, api } from './api';
import type { SheetPreview } from './sheet-import';

const MULTIPART = { headers: { 'Content-Type': 'multipart/form-data' } };

const form = (file: File) => {
  const f = new FormData();
  f.append('file', file);
  return f;
};

export const sheetImportApi = {
  templateUrl: `${API_URL}/sheet-import/template.csv`,
  preview: (journalId: string, file: File) =>
    api.post<SheetPreview>(`/journals/${journalId}/sheet-import/preview`, form(file), MULTIPART),
  run: (journalId: string, file: File) =>
    api.post<{ issue_ids: string[] }>(`/journals/${journalId}/sheet-import`, form(file), MULTIPART),
};
