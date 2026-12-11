/** The draft API calls (task S10); types and helpers are in submissions.ts. */
import { API_URL, api } from './api';
import type {
  Component,
  Contributor,
  ContributorInput,
  Declarations,
  Draft,
  DraftFile,
  DraftText,
  ReviewerSuggestion,
  RorOrganization,
  SubmissionDetail,
  SubmissionPage,
  SubmissionRow,
  SubmitResult,
  Suggestions,
} from './submissions';

const m = (id: string) => `/manuscripts/${id}`;

export const submissionsApi = {
  start: (shortName: string) => api.post<Draft>('/submissions/drafts', { short_name: shortName }),
  get: (id: string) => api.get<Draft>(`${m(id)}/draft`),
  remove: (id: string) => api.delete(m(id)),
  putText: (id: string, language: string, body: Omit<DraftText, 'language'>) =>
    api.put<DraftText>(`${m(id)}/texts/${encodeURIComponent(language)}`, body),
  /** An AI draft of the texts in another of the journal's languages (PB8). */
  translate: (id: string, language: string) => api.post<DraftText>(`${m(id)}/translations`, { language }),
  approveText: (id: string, language: string) =>
    api.post<DraftText>(`${m(id)}/texts/${encodeURIComponent(language)}/approve`),
  putReferences: (id: string, references: string[]) => api.put(`${m(id)}/references`, { references }),
  putCoverLetter: (id: string, coverLetter: string | null) =>
    api.put(`${m(id)}/cover-letter`, { cover_letter: coverLetter }),
  putContributors: (id: string, contributors: ContributorInput[]) =>
    api.put<Contributor[]>(`${m(id)}/contributors`, { contributors }),
  putDeclarations: (id: string, declarations: Declarations) =>
    api.put(`${m(id)}/declarations`, { declarations }),
  putSuggestions: (id: string, items: ReviewerSuggestion[]) =>
    api.put(`${m(id)}/reviewer-suggestions`, { reviewer_suggestions: items }),
  consent: (id: string) => api.post(`${m(id)}/consent`),
  upload: (id: string, file: File, stage: 'SUBMISSION' | 'SUPPLEMENT', component: Component | null) => {
    const form = new FormData();
    form.append('file', file);
    form.append('stage', stage);
    if (component) form.append('component', component);
    return api.post<DraftFile>(`${m(id)}/files`, form, { headers: { 'Content-Type': 'multipart/form-data' } });
  },
  removeFile: (id: string, fileId: string) => api.delete(`${m(id)}/files/${fileId}`),
  submit: (id: string) => api.post<SubmitResult>(`${m(id)}/submit`, { license_agreed: true }),
  cancelWait: (id: string) => api.post(`${m(id)}/coauthors/cancel`),
  extract: (id: string) => api.post(`${m(id)}/extract`),
  suggestions: (id: string) => api.get<Suggestions>(`${m(id)}/suggestions`),
  reviewSuggestions: (id: string, runId: string, choices: Record<string, unknown>) =>
    api.post<{ disposition: string }>(`${m(id)}/suggestions/${runId}/review`, choices),
  // Task S11: lists, detail views, withdrawal, co-author confirmation
  mine: () => api.get<SubmissionRow[]>('/me/submissions'),
  mineDetail: (id: string) => api.get<SubmissionDetail>(`/me/submissions/${id}`),
  withdraw: (id: string, reason: string) => api.post<SubmissionRow>(`${m(id)}/withdraw`, { reason }),
  journalList: (journalId: string, params: { state?: string; page?: number; page_size?: number }) =>
    api.get<SubmissionPage>(`/journals/${journalId}/submissions`, { params }),
  journalDetail: (journalId: string, id: string) =>
    api.get<SubmissionDetail>(`/journals/${journalId}/submissions/${id}`),
  peekAuthorship: (token: string) =>
    api.post<{ contributor_name: string; title: string; journal_name: string; submitter_name: string }>(
      '/coauthor-confirmations/peek', { token }),
  confirmAuthorship: (token: string) =>
    api.post<{ submitted: boolean }>('/coauthor-confirmations/confirm', { token }),
  declineAuthorship: (token: string, reason: string | null) =>
    api.post('/coauthor-confirmations/decline', { token, reason }),
  // Decision 3: organisations matching what the author typed; [] when ROR is unreachable
  rorSearch: (q: string, signal?: AbortSignal) =>
    api.get<RorOrganization[]>('/ror/organizations', { params: { q }, signal }),
};

/** File downloads (SPEC-files R3): a short-lived link, relative to the API. */
export const filesApi = {
  downloadLink: (fileId: string) => api.get<{ url: string; filename: string }>(`/files/${fileId}/download`),
  absolute: (url: string) => `${API_URL}${url}`,
};
