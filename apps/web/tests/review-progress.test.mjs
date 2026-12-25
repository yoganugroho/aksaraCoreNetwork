// Live review progress from src/lib/review-progress.ts.
// Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import {
  AGENT_LABELS,
  END_EVENTS,
  PROGRESS_EVENTS,
  nextProgress,
} from '../src/lib/review-progress.ts';

const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');
const API = '../../api/app/';

test('the agents are the ones the API runs, and each has a name', () => {
  const api = [...read(`${API}ai_review/agents.py`).matchAll(/return "(\w+_agent)"/g)];
  assert.deepEqual(Object.keys(AGENT_LABELS).sort(), api.map((m) => m[1]).sort());
  const { agents } = JSON.parse(read('../messages/en.json')).manuscripts.workspace;
  for (const label of Object.values(AGENT_LABELS)) assert.ok(agents[label], label);
});

test('the events are the ones the API sends', () => {
  const sent = read(`${API}ai_review/pipeline.py`) + read(`${API}ai_review/reviews.py`);
  for (const name of [...PROGRESS_EVENTS, ...END_EVENTS]) {
    assert.ok(sent.includes(`"${name}"`), name);
  }
});

test('an agent starts, then completes or fails', () => {
  let p = nextProgress({}, 'review_started', { total_agents: 6 });
  p = nextProgress(p, 'agent_started', { agent: 'scope_agent', step: 1, total: 6 });
  assert.deepEqual(p, { scope_agent: 'started' });
  p = nextProgress(p, 'agent_completed', { agent: 'scope_agent', score: 7, error: null });
  assert.deepEqual(p, { scope_agent: 'completed' });
  p = nextProgress(p, 'agent_started', { agent: 'methodology_agent', step: 2, total: 6 });
  p = nextProgress(p, 'agent_completed', { agent: 'methodology_agent', error: 'timeout' });
  p = nextProgress(p, 'agent_started', { agent: 'writing_agent', step: 3, total: 6 });
  assert.deepEqual(p, {
    scope_agent: 'completed',
    methodology_agent: 'failed',
    writing_agent: 'started',
  });
  assert.deepEqual(nextProgress(p, 'review_started', {}), {});
});

test('a page opened mid-review, or that missed an event, shows the earlier agents as over', () => {
  const p = { scope_agent: 'failed', methodology_agent: 'started' };
  assert.deepEqual(nextProgress(p, 'agent_started', { agent: 'writing_agent' }), {
    scope_agent: 'failed',
    methodology_agent: 'completed',
    writing_agent: 'started',
  });
  assert.deepEqual(nextProgress({}, 'agent_started', { agent: 'writing_agent' }), {
    scope_agent: 'completed',
    methodology_agent: 'completed',
    writing_agent: 'started',
  });
});
