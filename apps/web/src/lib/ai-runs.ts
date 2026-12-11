/**
 * AI helpers for the AI Providers, journal AI and "My AI runs" pages
 * (SPEC-ai-gateway R2–R4): refusal sentences, provider names, cost and
 * month values (formatted by useDates). No runtime imports, so tests/ai-runs.test.mjs can load
 * this file directly.
 */

/** The refusal reasons of the API's policy check (R2); each one's sentence is ai.refusals.<reason>. */
export const REFUSAL_REASONS: readonly string[] = [
  'ai-disabled',
  'no-key',
  'journal-ai-off',
  'assistant-not-allowed',
  'no-journal-key',
  'provider-not-allowed',
  'no-author-consent',
  'blinded-input-required',
];

/**
 * Why a personal AI run (like the AI pre-review) would be refused before it
 * starts, from GET /ai-providers/: the refusal reason, or null when it can run.
 */
export function personalAiBlock(list: {
  ai_enabled: boolean;
  items: readonly { is_active: boolean }[];
}): 'ai-disabled' | 'no-key' | null {
  if (!list.ai_enabled) return 'ai-disabled';
  return list.items.some((c) => c.is_active) ? null : 'no-key';
}

/** A translator for ai (next-intl's, or createTranslator's in tests). */
export interface AiT {
  (key: string, values?: Record<string, string | number>): string;
  has: (key: string) => boolean;
}

/** A refusal reason in words, or the reason itself when it has none. */
export function refusalReason(reason: string, t: AiT): string {
  // i18n: t = ai
  return t.has(`refusals.${reason}`) ? t(`refusals.${reason}`) : reason;
}

const REFUSED_TYPE = '/errors/ai-policy-refused';

/**
 * The sentence for an AI refusal (a 403 problem of type ai-policy-refused),
 * or null when the error is anything else.
 */
export function refusalMessage(err: unknown, t: AiT): string | null {
  // i18n: t = ai
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (!detail || typeof detail !== 'object') return null;
  const problem = detail as { type?: unknown; reason?: unknown; detail?: unknown };
  if (typeof problem.type !== 'string' || !problem.type.endsWith(REFUSED_TYPE)) return null;
  if (typeof problem.reason === 'string' && t.has(`refusals.${problem.reason}`)) return t(`refusals.${problem.reason}`);
  return typeof problem.detail === 'string' && problem.detail ? problem.detail : t('refused');
}

export const AI_PROVIDERS = [
  { value: 'openai',       label: 'OpenAI',        placeholder: 'sk-...',          models: ['gpt-6.2-sol', 'gpt-6.2-astra', 'gpt-6.1-terra', 'gpt-6-luna'] },
  { value: 'anthropic',    label: 'Anthropic',      placeholder: 'sk-ant-...',      models: ['claude-sonnet-5-5', 'claude-opus-5-5', 'claude-fable-5-2', 'claude-haiku-5-5'] },
  { value: 'google',       label: 'Google Gemini',  placeholder: 'AIza...',         models: ['gemini-3.8-flash', 'gemini-4-carbon', 'gemini-4-hydrogen', 'gemini-3.5-flash-lite'] },
  { value: 'openrouter',   label: 'OpenRouter',     placeholder: 'sk-or-...',       models: ['anthropic/claude-sonnet-5.5', 'openai/gpt-6.2-sol', 'anthropic/claude-opus-5.5', 'openai/gpt-6.2-astra', 'google/gemini-4-carbon'] },
  { value: 'ollama',       label: 'Ollama (Local)', placeholder: '',                models: ['gemma4', 'qwen3.8', 'qwen3.5', 'gpt-oss', 'deepseek-r1', 'llama3.1'] },
  { value: 'azure_openai', label: 'Azure OpenAI',   placeholder: 'your-api-key',    models: ['gpt-6.2-sol', 'gpt-6.2-astra', 'gpt-6.1-terra', 'gpt-6-luna'] },
] as const;

export const providerLabel = (p: string | null | undefined): string =>
  (p && AI_PROVIDERS.find((x) => x.value === p)?.label) || p || '—';

/** The catalog's name for an assistant; assistants that only exist in personal
 * mode (missing from the journal catalog) are ai.personal.<id>. */
export function assistantLabel(id: string, t: AiT, catalog: readonly { id: string; name: string }[] = []): string {
  // i18n: t = ai
  return catalog.find((a) => a.id === id)?.name ?? (t.has(`personal.${id}`) ? t(`personal.${id}`) : id);
}

/** A USD amount from the API (a decimal string) as a number; null when the price is unknown
 * (ai.unknownCost). useDates().usd formats it. */
export function costUsd(cost: string | number | null | undefined): number | null {
  if (cost === null || cost === undefined || cost === '') return null;
  return Number(cost);
}

/** "2026-11" → the first of that month, in UTC (months are UTC on the API); useDates().month names it. */
export function monthStart(month: string): Date {
  const [year, m] = month.split('-').map(Number);
  return new Date(Date.UTC(year, m - 1, 1));
}

/** A run's statuses, for the filter; each is ai.runStatus.<STATUS>. */
export const RUN_STATUSES: readonly string[] = ['SUCCEEDED', 'FAILED', 'REFUSED'];

export const AI_RUNS_PAGE_SIZE = 50;
