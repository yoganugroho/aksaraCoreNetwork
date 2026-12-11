/** The publishing staff API calls (task PB6); types and helpers are in publishing.ts. */
import { api } from './api';
import type {
  Article,
  ArticleDetail,
  ArticleFields,
  Issue,
  IssueDetail,
  PublishCheck,
  ReferenceDraft,
  TextRow,
} from './publishing';

const MULTIPART = { headers: { 'Content-Type': 'multipart/form-data' } };

export interface IssueInput {
  volume: number | null;
  number: string | null;
  year: number;
  title: string | null;
  cover_date: string | null;
}

export const publishingApi = {
  issues: (journalId: string) => api.get<Issue[]>(`/journals/${journalId}/issues`),
  createIssue: (journalId: string, body: IssueInput) => api.post<Issue>(`/journals/${journalId}/issues`, body),
  issue: (issueId: string) => api.get<IssueDetail>(`/issues/${issueId}`),
  reorder: (issueId: string, articleIds: string[]) =>
    api.put<IssueDetail>(`/issues/${issueId}/order`, { article_ids: articleIds }),
  check: (issueId: string) => api.get<PublishCheck>(`/issues/${issueId}/publish-check`),
  publish: (issueId: string) => api.post<Issue>(`/issues/${issueId}/publish`),

  schedule: (issueId: string, manuscriptId: string) =>
    api.post<Article>(`/issues/${issueId}/articles`, { manuscript_id: manuscriptId }),
  enterByHand: (journalId: string, issueId: string, fields: ArticleFields, doi: string | null, file: File) => {
    const form = new FormData();
    form.append('article', JSON.stringify({ issue_id: issueId, ...fields, doi }));
    form.append('file', file);
    return api.post<Article>(`/journals/${journalId}/articles`, form, MULTIPART);
  },

  attachGalley: (articleId: string, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return api.put<Article>(`/articles/${articleId}/galley`, form, MULTIPART);
  },

  article: (articleId: string) => api.get<ArticleDetail>(`/articles/${articleId}`),
  edit: (articleId: string, fields: Partial<ArticleFields>) => api.put<Article>(`/articles/${articleId}`, fields),
  setDoi: (articleId: string, doi: string | null) => api.put<Article>(`/articles/${articleId}/doi`, { doi }),
  unschedule: (articleId: string) => api.delete<void>(`/articles/${articleId}`),
  withdraw: (articleId: string, reason: string) => api.post<Article>(`/articles/${articleId}/withdraw`, { reason }),
  translate: (articleId: string, language: string) =>
    api.post<TextRow>(`/articles/${articleId}/translations`, { language }),
  structureReferences: (articleId: string) =>
    api.post<{ run_id: string; drafts: ReferenceDraft[] }>(`/articles/${articleId}/references/structure`),
  decideReferences: (articleId: string, runId: string, accepted: ReferenceDraft[]) =>
    api.post(`/articles/${articleId}/references/structure/${runId}/decide`, { accepted }),
  approveText: (articleId: string, language: string) =>
    api.post<TextRow>(`/articles/${articleId}/texts/${encodeURIComponent(language)}/approve`),
};
