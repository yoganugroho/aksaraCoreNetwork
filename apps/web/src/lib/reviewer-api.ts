/** The reviewer's API calls (task P9); types and helpers are in reviewer.ts. */
import { api } from './api';
import type { Accepted, AssistantComment, AssistantView, Form, ReviewDraft, ReviewerFile } from './reviewer';

const a = (id: string) => `/reviews/assignments/${id}`;

export const reviewerApi = {
  // The token travels in the body, never the path (it stays out of access logs)
  peek: (token: string) => api.post<unknown>('/review-invitations/peek', { token }),
  accept: (token: string) => api.post<Accepted>('/review-invitations/accept', { token }),
  register: (token: string, body: { full_name: string; password: string; affiliation: string | null }) =>
    api.post<Accepted>('/review-invitations/register', { token, ...body }),
  decline: (token: string, reason: string | null, suggestedAlternate: string | null) =>
    api.post('/review-invitations/decline', { token, reason, suggested_alternate: suggestedAlternate }),

  mine: () => api.get<unknown[]>('/reviews/assignments'),
  portal: (id: string) => api.get<unknown>(a(id)),
  save: (id: string, fields: Partial<Form>) => api.put<ReviewDraft>(`${a(id)}/review`, fields),
  attach: (id: string, file: File) => {
    const body = new FormData();
    body.append('file', file);
    return api.post<ReviewerFile>(`${a(id)}/attachments`, body);
  },
  submit: (id: string) => api.post<ReviewDraft>(`${a(id)}/submit`),

  assistant: (id: string) => api.get<AssistantView>(`${a(id)}/assistant`),
  startAssistant: (id: string) => api.post<AssistantView>(`${a(id)}/assistant`),
  choose: (id: string, commentId: string, action: 'keep' | 'edit' | 'discard', text?: string) =>
    api.put<AssistantComment>(`${a(id)}/assistant/comments/${commentId}`, { action, text: text ?? null }),

  /** A file's bytes, through a short-lived download link (files R3). */
  fileBlob: async (fileId: string) => {
    const { data } = await api.get<{ url: string }>(`/files/${fileId}/download`);
    return (await api.get<Blob>(data.url, { responseType: 'blob' })).data;
  },
};
