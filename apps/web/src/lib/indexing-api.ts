/** The indexing staff API calls (tasks/indexing X13, X14); types and helpers are in indexing.ts. */
import { api } from './api';
import type { DepositAttempt, DepositTarget, IndexingSettings, IndexingSettingsUpdate } from './indexing';

export const indexingApi = {
  settings: (journalId: string) => api.get<IndexingSettings>(`/journals/${journalId}/indexing-settings`),
  saveSettings: (journalId: string, body: IndexingSettingsUpdate) =>
    api.put<IndexingSettings>(`/journals/${journalId}/indexing-settings`, body),

  deposits: (articleId: string) => api.get<DepositAttempt[]>(`/articles/${articleId}/deposits`),
  retry: (articleId: string, target: DepositTarget) =>
    api.post<DepositAttempt>(`/articles/${articleId}/deposits/${target.toLowerCase()}`),
};
