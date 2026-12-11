/** The editorial-workflow API calls (task W6); types and helpers are in workflow.ts. */
import { api } from './api';
import type { DeskContext, DeskMessage, Editor, FlagChoice, Queue, SubmissionCheck, Timeline } from './workflow';

const m = (id: string) => `/manuscripts/${id}`;

export const workflowApi = {
  queue: (journalId: string, params: { mine?: boolean; editor_id?: string }) =>
    api.get<Queue>(`/journals/${journalId}/queue`, { params }),
  editors: (id: string) => api.get<Editor[]>(`${m(id)}/editors`),
  assign: (id: string, userId: string) => api.post<Editor[]>(`${m(id)}/editors`, { user_id: userId }),
  makeLead: (id: string, userId: string) => api.post<Editor[]>(`${m(id)}/editors/${userId}/lead`),
  removeEditor: (id: string, userId: string) => api.delete<Editor[]>(`${m(id)}/editors/${userId}`),
  desk: (id: string) => api.get<DeskContext>(`${m(id)}/desk`),
  render: (id: string, templateId: string, reasons: string[]) =>
    api.post<{ text: string }>(`${m(id)}/desk/render`, { template_id: templateId, reasons }),
  reject: (id: string, templateId: string, body: string) =>
    api.post<DeskMessage>(`${m(id)}/desk/reject`, { template_id: templateId, body }),
  return: (id: string, templateId: string, body: string, reasons: string[]) =>
    api.post<DeskMessage>(`${m(id)}/desk/return`, { template_id: templateId, body, reasons }),
  goToDecision: (id: string) => api.post<{ editorial_state: string }>(`${m(id)}/desk/go-to-decision`),
  // peer-review (P2) starts the round; the reviewers are invited from its page
  sendToReview: (id: string) => api.post(`${m(id)}/rounds`),
  timeline: (id: string) => api.get<Timeline>(`${m(id)}/timeline`),
  runCheck: (id: string) => api.post<{ status: 'queued' }>(`${m(id)}/submission-check`),
  check: (id: string) => api.get<SubmissionCheck | null>(`${m(id)}/submission-check`),
  reviewCheck: (id: string, runId: string, choices: FlagChoice[]) =>
    api.post<{ disposition: string }>(`${m(id)}/submission-check/${runId}/review`, { choices }),
};
