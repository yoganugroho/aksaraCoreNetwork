/** The reviewer pool API calls (tasks/pool-connector PC9, PC10); types and helpers are in pool.ts. */
import { api } from './api';
import type {
  PoolApplicant,
  PoolConnection,
  PoolFields,
  PoolJob,
  PoolJobIn,
  PoolSearch,
  PoolSettings,
  PoolTest,
} from './pool';

const jobs = (id: string, n: number) => `/manuscripts/${id}/rounds/${n}/pool-jobs`;
const review = (assignmentId: string) => `/review-assignments/${assignmentId}/pool`;

export const poolApi = {
  settings: () => api.get<PoolSettings>('/admin/pool/settings'),
  saveSettings: (arn_base_url: string) => api.put<PoolSettings>('/admin/pool/settings', { arn_base_url }),

  connection: (journalId: string) => api.get<PoolConnection>(`/journals/${journalId}/pool`),
  connect: (journalId: string, key: string, webhook_secret: string) =>
    api.put<PoolConnection>(`/journals/${journalId}/pool`, { key, webhook_secret }),
  test: (journalId: string) => api.post<PoolTest>(`/journals/${journalId}/pool/test`),
  disconnect: (journalId: string) => api.delete(`/journals/${journalId}/pool`),

  // The round's panel (PC10)
  fields: (journalId: string) => api.get<PoolFields>(`/journals/${journalId}/pool/fields`),
  search: (journalId: string, topic: string, field?: string) =>
    api.get<PoolSearch>(`/journals/${journalId}/pool/search`, { params: { topic, ...(field ? { field } : {}) } }),
  jobs: (id: string, n: number) => api.get<PoolJob[]>(jobs(id, n)),
  post: (id: string, n: number, body: PoolJobIn) => api.post<PoolJob>(jobs(id, n), body),
  applicants: (id: string, n: number, jobId: string) =>
    api.get<{ applicants: PoolApplicant[] }>(`${jobs(id, n)}/${jobId}/applicants`),
  invite: (id: string, n: number, jobId: string, reviewerId: string) =>
    api.post(`${jobs(id, n)}/${jobId}/invite`, { reviewer_id: reviewerId }),
  confirm: (id: string, n: number, jobId: string, reviewerId: string, confirm = false) =>
    api.post<PoolJob>(`${jobs(id, n)}/${jobId}/confirm`, { reviewer_id: reviewerId, confirm }),

  approve: (assignmentId: string, rating: number | null) =>
    api.post(`${review(assignmentId)}/approve`, rating === null ? {} : { rating }),
  revision: (assignmentId: string, reason: string) => api.post(`${review(assignmentId)}/revision`, { reason }),
  reject: (assignmentId: string, reason: string) => api.post(`${review(assignmentId)}/reject`, { reason }),
};
