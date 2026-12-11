/** The production API calls (task T6); types and helpers are in production.ts. */
import { api } from './api';
import type { CopyeditRound, Galley, ProductionQueueRow, ProductionView, Proof } from './production';

const p = (id: string) => `/manuscripts/${id}/production`;
const MULTIPART = { headers: { 'Content-Type': 'multipart/form-data' } };

function form(fields: Record<string, string | File | null | undefined>): FormData {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) {
    if (value !== null && value !== undefined && value !== '') data.append(key, value);
  }
  return data;
}

export const productionApi = {
  view: (id: string) => api.get<ProductionView>(p(id)),
  queue: (journalId: string) => api.get<{ items: ProductionQueueRow[] }>(`/journals/${journalId}/production-queue`),

  skipCopyedit: (id: string, note: string) => api.post<{ editorial_state: string }>(`${p(id)}/skip-copyedit`, { note }),
  sendCopyedit: (id: string, note: string, file: File) =>
    api.post<CopyeditRound>(`${p(id)}/copyedit-rounds`, form({ note, file }), MULTIPART),
  approveCopyedit: (id: string, n: number, note?: string) =>
    api.post<CopyeditRound>(`${p(id)}/copyedit-rounds/${n}/approve`, form({ note }), MULTIPART),
  requestChanges: (id: string, n: number, note: string, file?: File | null) =>
    api.post<CopyeditRound>(`${p(id)}/copyedit-rounds/${n}/request-changes`, form({ note, file }), MULTIPART),

  uploadGalley: (id: string, file: File) => api.post<Galley>(`${p(id)}/galleys`, form({ file }), MULTIPART),
  requestProof: (id: string) => api.post<Proof>(`${p(id)}/proofs`),
  approveProof: (id: string, proofId: string, note?: string) =>
    api.post<Proof>(`${p(id)}/proofs/${proofId}/approve`, form({ note }), MULTIPART),
  sendCorrections: (id: string, proofId: string, note: string, file?: File | null) =>
    api.post<Proof>(`${p(id)}/proofs/${proofId}/corrections`, form({ note, file }), MULTIPART),
  signOff: (id: string, proofId: string, reason?: string) =>
    api.post<Proof>(`${p(id)}/proofs/${proofId}/sign-off`, form({ reason }), MULTIPART),
};
