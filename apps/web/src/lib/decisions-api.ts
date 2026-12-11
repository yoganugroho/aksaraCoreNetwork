/** The decisions API calls (task D7); types and helpers are in decisions.ts. */
import { api } from './api';
import type { AuthorDecision, DecisionContext, DecisionType, Draft, DraftFields, Preview, Recommendation } from './decisions';
import type { ReviewFile } from './peer-review';

const m = (id: string) => `/manuscripts/${id}`;
const d = (id: string, draftId: string) => `${m(id)}/decisions/${draftId}`;

export const decisionsApi = {
  context: (id: string) => api.get<DecisionContext>(`${m(id)}/decision-context`),
  recommend: (id: string, type: DecisionType, note: string) =>
    api.post<Recommendation>(`${m(id)}/recommendations`, { type, note }),
  create: (id: string, fields: DraftFields) => api.post<Draft>(`${m(id)}/decisions`, fields),
  /** Only the fields given change; `letter_text: null` fills the template in again. */
  update: (id: string, draftId: string, fields: Partial<DraftFields>) => api.put<Draft>(d(id, draftId), fields),
  preview: (id: string, draftId: string) => api.get<Preview>(`${d(id, draftId)}/preview`),
  aiDraft: (id: string, draftId: string) => api.post<Draft>(`${d(id, draftId)}/ai-draft`),
  attach: (id: string, draftId: string, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return api.post<ReviewFile>(`${d(id, draftId)}/attachments`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  },
  send: (id: string, draftId: string) => api.post<Draft>(`${d(id, draftId)}/send`),
  /** The author's view (R6): the sent letters and what they released. */
  forAuthor: (id: string) => api.get<AuthorDecision[]>(`${m(id)}/decisions`),
};
