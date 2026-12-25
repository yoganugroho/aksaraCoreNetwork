// Live progress of an AI review: the events of GET /jobs/{id}/stream
// (apps/api/app/routers/jobs_stream.py), as the review page shows them.

/** The API's agent names, in the order they run → their name in manuscripts.workspace.agents. */
export const AGENT_LABELS: Record<string, string> = {
  scope_agent: 'scope_review',
  methodology_agent: 'methodology_review',
  writing_agent: 'writing_review',
  compliance_agent: 'compliance_review',
  domain_expert_agent: 'domain_expert',
  meta_reviewer_agent: 'meta_review',
};

export const PROGRESS_EVENTS = ['review_started', 'agent_started', 'agent_completed'] as const;
export const END_EVENTS = ['review_complete', 'review_failed'] as const;

export type AgentStatus = 'started' | 'completed' | 'failed';
export type AgentProgress = Record<string, AgentStatus>;

export function nextProgress(
  progress: AgentProgress,
  event: (typeof PROGRESS_EVENTS)[number],
  data: { agent?: string; error?: string | null },
): AgentProgress {
  if (event === 'review_started') return {}; // also when a failed run starts over
  if (!data.agent) return progress;
  if (event === 'agent_completed') {
    return { ...progress, [data.agent]: data.error ? 'failed' : 'completed' };
  }
  // Agents run one after another, so the ones before this are over, also when
  // the page was opened, or connected again, too late to hear about them.
  const names = Object.keys(AGENT_LABELS);
  const before = names.slice(0, Math.max(names.indexOf(data.agent), 0));
  const over = before.map((name) => [name, progress[name] === 'failed' ? 'failed' : 'completed']);
  return { ...progress, ...Object.fromEntries(over), [data.agent]: 'started' };
}
