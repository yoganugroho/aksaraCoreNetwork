/** The peer-review API calls for editors (task P8); types and helpers are in peer-review.ts. */
import { api } from './api';
import type { Assignment, CopyFile, Invite, Review, Round } from './peer-review';

const m = (id: string) => `/manuscripts/${id}`;
const a = (id: string) => `/review-assignments/${id}`;

export const peerReviewApi = {
  rounds: (id: string) => api.get<Round[]>(`${m(id)}/rounds`),
  close: (id: string, n: number, reason: string | null) => api.post<Round>(`${m(id)}/rounds/${n}/close`, { reason }),
  reopen: (id: string, n: number) => api.post<Round>(`${m(id)}/rounds/${n}/reopen`),
  invitations: (id: string, n: number) => api.get<Assignment[]>(`${m(id)}/rounds/${n}/invitations`),
  invite: (id: string, n: number, body: Invite) => api.post<Assignment>(`${m(id)}/rounds/${n}/invitations`, body),
  cancel: (assignmentId: string) => api.post<Assignment>(`${a(assignmentId)}/cancel`),
  resend: (assignmentId: string) => api.post<Assignment>(`${a(assignmentId)}/resend`),
  extend: (assignmentId: string, dueAt: string) => api.post<Assignment>(`${a(assignmentId)}/extend`, { due_at: dueAt }),
  reviews: (id: string) => api.get<Review[]>(`${m(id)}/reviews`),
  // The staff file list carries the scan report (files R4)
  files: (id: string) => api.get<CopyFile[]>(`${m(id)}/files`),
  confirmCopy: (fileId: string, acknowledgeWarnings: boolean) =>
    api.post<CopyFile>(`/files/${fileId}/confirm-review-copy`, { acknowledge_warnings: acknowledgeWarnings }),
};
