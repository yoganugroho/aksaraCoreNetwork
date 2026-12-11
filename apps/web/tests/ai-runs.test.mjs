// AI helpers from src/lib/ai-runs.ts (SPEC-ai-gateway R2, R4; task G10).
// Run with: pnpm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createTranslator } from 'next-intl';

import {
  AI_PROVIDERS,
  REFUSAL_REASONS,
  assistantLabel,
  costUsd,
  monthStart,
  personalAiBlock,
  refusalMessage,
} from '../src/lib/ai-runs.ts';
import { canManageJournalAI, canViewAILedger } from '../src/lib/journalAccess.ts';

const messages = JSON.parse(readFileSync(new URL('../messages/en.json', import.meta.url), 'utf8'));
const t = createTranslator({ locale: 'en', messages, namespace: 'ai' });

const refusal = (reason, detail = 'Server sentence.') => ({
  response: {
    status: 403,
    data: {
      detail: {
        type: 'https://aksara.science/errors/ai-policy-refused',
        title: 'AI Call Refused',
        status: 403,
        detail,
        reason,
      },
    },
  },
});

test('every refusal reason of the API has its own sentence', () => {
  const reasons = [
    'ai-disabled', 'no-key', 'journal-ai-off', 'assistant-not-allowed',
    'no-journal-key', 'provider-not-allowed', 'no-author-consent',
    'blinded-input-required',
  ];
  assert.deepEqual([...REFUSAL_REASONS].sort(), [...reasons].sort());
  assert.deepEqual(Object.keys(messages.ai.refusals).sort(), [...reasons].sort());
  const sentences = reasons.map((r) => refusalMessage(refusal(r), t));
  assert.equal(new Set(sentences).size, reasons.length);
  for (const s of sentences) assert.match(s, /\.$/);
});

test('a refusal reads as its sentence, not the generic error', () => {
  assert.equal(refusalMessage(refusal('no-key'), t), messages.ai.refusals['no-key']);
});

test('an unknown reason falls back to the server sentence', () => {
  assert.equal(refusalMessage(refusal('new-rule', 'Something new.'), t), 'Something new.');
  assert.equal(refusalMessage(refusal('new-rule', ''), t), 'The AI request was refused.');
});

test('anything that is not a refusal gives null', () => {
  assert.equal(refusalMessage(new Error('network'), t), null);
  assert.equal(refusalMessage({ response: { status: 403, data: { detail: 'Forbidden' } } }, t), null);
  assert.equal(
    refusalMessage({ response: { status: 403, data: { detail: { type: 'x/forbidden', reason: 'no-key' } } } }, t),
    null,
  );
  assert.equal(refusalMessage(undefined, t), null);
});

test('costs: known values in dollars, unknown said so', () => {
  assert.equal(costUsd('0.010000'), 0.01);
  assert.equal(costUsd('12.5'), 12.5);
  assert.equal(costUsd('0'), 0);
  assert.equal(costUsd(null), null);
  assert.equal(costUsd(undefined), null);
});

test('months and assistants read as words', () => {
  assert.equal(monthStart('2026-11').toISOString(), '2026-11-01T00:00:00.000Z');
  const catalog = [{ id: 'REVIEW_ASSISTANT', name: 'Review assistant' }];
  assert.equal(assistantLabel('REVIEW_ASSISTANT', t, catalog), 'Review assistant');
  assert.equal(assistantLabel('PERSONAL_REVIEW', t, catalog), 'Personal review');
  assert.equal(assistantLabel('SOMETHING_NEW', t, catalog), 'SOMETHING_NEW');
});

test('who sees the journal AI page: managers manage, editors-in-chief read', () => {
  const me = (role) => ({ roles: [], memberships: [{ journal_id: 'j1', role }] });
  assert.equal(canManageJournalAI(me('JOURNAL_MANAGER'), 'j1'), true);
  assert.equal(canViewAILedger(me('JOURNAL_MANAGER'), 'j1'), true);
  assert.equal(canManageJournalAI(me('EDITOR_IN_CHIEF'), 'j1'), false);
  assert.equal(canViewAILedger(me('EDITOR_IN_CHIEF'), 'j1'), true);
  assert.equal(canViewAILedger(me('ASSOCIATE_EDITOR'), 'j1'), false);
  assert.equal(canViewAILedger(me('JOURNAL_MANAGER'), 'other'), false);
  const admin = { roles: ['SUPER_ADMIN'], memberships: [] };
  assert.equal(canManageJournalAI(admin, 'j1'), true);
  assert.equal(canViewAILedger(admin, 'j1'), true);
});

test('AI_PROVIDERS lists the latest models for each provider', () => {
  const providers = Object.fromEntries(AI_PROVIDERS.map((p) => [p.value, p.models]));

  // Defaults are the current recommended model per provider (checked 2026-11-18)
  assert.equal(providers.openai[0], 'gpt-6.2-sol');
  assert.equal(providers.anthropic[0], 'claude-sonnet-5-5');
  assert.equal(providers.google[0], 'gemini-3.8-flash');
  assert.equal(providers.openrouter[0], 'anthropic/claude-sonnet-5.5');
  assert.equal(providers.ollama[0], 'gemma4');
  assert.equal(providers.azure_openai[0], 'gpt-6.2-sol');

  // Retired or shut-down models are gone
  assert.ok(!providers.anthropic.includes('claude-3-7-sonnet-20250219'));
  assert.ok(!providers.openai.includes('o1'));
  assert.ok(!providers.google.includes('gemini-2.0-flash'));
});


test('personalAiBlock: site AI off wins, then an active personal key is needed', () => {
  const on = { is_active: true };
  const off = { is_active: false };
  assert.equal(personalAiBlock({ ai_enabled: false, items: [on] }), 'ai-disabled');
  assert.equal(personalAiBlock({ ai_enabled: true, items: [] }), 'no-key');
  assert.equal(personalAiBlock({ ai_enabled: true, items: [off] }), 'no-key');
  assert.equal(personalAiBlock({ ai_enabled: true, items: [off, on] }), null);
});
