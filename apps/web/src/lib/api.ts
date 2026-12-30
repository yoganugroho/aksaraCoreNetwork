/**
 * API client — axios instance configured for the Aksara Core Network API.
 * Uses httpOnly cookies (set by server) — no manual token handling needed.
 */
import axios from 'axios';
import type { DemoRole, DemoStatus } from './demo';

export const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

export const api = axios.create({
  baseURL: API_URL,
  withCredentials: true, // Send httpOnly cookies on every request
  headers: {
    'Content-Type': 'application/json',
  },
});

// Auto-refresh on 401
//
// The backend rotates the refresh token on every use and rejects the old
// one, so concurrent 401s must share ONE in-flight refresh: a second
// refresh would present the already-rotated token and log the user out.
let refreshInFlight: Promise<unknown> | null = null;

function refreshSession(): Promise<unknown> {
  refreshInFlight ??= api.post('/auth/refresh').finally(() => {
    refreshInFlight = null;
  });
  return refreshInFlight;
}

// Failing on these means bad credentials, not an expired access token
const NO_REFRESH_ENDPOINTS = ['/auth/refresh', '/auth/login', '/auth/register'];

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config;
    const url: string = originalRequest?.url ?? '';
    const canRefresh = !NO_REFRESH_ENDPOINTS.some((path) => url.includes(path));

    if (error.response?.status === 401 && !originalRequest._retry && canRefresh) {
      originalRequest._retry = true;
      try {
        await refreshSession();
        return api(originalRequest);
      } catch (refreshError) {
        // /auth/me is the session probe AuthProvider runs on every page,
        // including public ones; it reports "logged out" to the caller and
        // the dashboard layout redirects. Anything else means the session
        // died mid-use, so send the user to log in.
        const isSessionProbe = url.includes('/auth/me');
        if (
          !isSessionProbe &&
          typeof window !== 'undefined' &&
          window.location.pathname !== '/login'
        ) {
          window.location.href = '/login';
        }
        return Promise.reject(refreshError);
      }
    }
    return Promise.reject(error);
  }
);

// ── Auth ──────────────────────────────────────────────────────────────────

export interface RegisterRequest {
  email: string;
  full_name: string;
  password: string;
  affiliation?: string;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface UserMe {
  id: string;
  email: string;
  full_name: string;
  orcid_id?: string;
  affiliation?: string;
  expertise_keywords: string[];
  is_verified: boolean;
  is_active: boolean;
  /** The interface language chosen (tasks/web-i18n L4); null is English. */
  ui_language?: string | null;
  /** Platform roles, e.g. 'SUPER_ADMIN'. Use to hide actions the API would 403. */
  roles: string[];
  /** Journal-scoped roles. Use the helpers in journalAccess.ts to read them. */
  memberships?: MembershipSummary[];
}

export type JournalRole =
  | 'SUPER_ADMIN'
  | 'PUBLISHER_ADMIN'
  | 'JOURNAL_MANAGER'
  | 'EDITOR_IN_CHIEF'
  | 'ASSOCIATE_EDITOR'
  | 'REVIEWER'
  | 'AUTHOR';

export interface MembershipSummary {
  journal_id: string;
  journal_name: string;
  journal_short_name: string;
  role: JournalRole;
}

export function isSuperAdmin(user: UserMe | null | undefined): boolean {
  return user?.roles?.includes('SUPER_ADMIN') ?? false;
}

/** The HTTP status of a failed axios call, if it got a response. */
export function httpStatus(err: unknown): number | undefined {
  return (err as { response?: { status?: number } })?.response?.status;
}

/**
 * Human-readable message for a failed API call.
 *
 * FastAPI returns `detail` either as a string or as an RFC 7807 problem
 * object ({ type, title, status, detail }); rendering the object directly
 * crashes React. A 403 gets `forbiddenMessage` when the caller provides one.
 */
export function apiErrorMessage(err: unknown, fallback: string, forbiddenMessage?: string): string {
  const response = (err as { response?: { status?: number; data?: { detail?: unknown } } })?.response;
  if (response?.status === 403 && forbiddenMessage) return forbiddenMessage;

  const detail = response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (detail && typeof detail === 'object') {
    const inner = (detail as { detail?: unknown; title?: unknown }).detail ?? (detail as { title?: unknown }).title;
    if (typeof inner === 'string' && inner) return inner;
  }
  return fallback;
}

export const authApi = {
  register: (data: RegisterRequest) => api.post<UserMe>('/auth/register', data),
  login: (data: LoginRequest) => api.post<{ message: string }>('/auth/login', data),
  logout: () => api.post<{ message: string }>('/auth/logout'),
  me: () => api.get<UserMe>('/auth/me'),
  refresh: () => api.post('/auth/refresh'),
  /** Always 202 with the same message, whether or not the email exists. */
  requestPasswordReset: (email: string) =>
    api.post<{ message: string }>('/auth/password-reset/request', { email }),
  /** 204 on success; 400 for any used, expired or unknown link. */
  confirmPasswordReset: (token: string, new_password: string) =>
    api.post('/auth/password-reset/confirm', { token, new_password }),
  /** 204 on success; 400 for any used, expired or unknown link. */
  verifyEmail: (token: string) => api.post('/auth/verify-email', { token }),
  /** Signed in. Always 204; nothing is sent if already verified or over the hourly limit. */
  resendVerification: () => api.post('/auth/verify-email/resend'),
  /** English (null or 'en') or an installed language pack's locale. */
  setUiLanguage: (ui_language: string | null) =>
    api.put<{ ui_language: string | null }>('/auth/me/ui-language', { ui_language }),
  /** Download my data as JSON (SPEC-identity R5); 429 within an hour of the last one. */
  exportMyData: () => api.get<unknown>('/auth/me/export'),
  /** 204 and signed out; 403 for a wrong password, 409 for a journal's last manager. */
  deleteAccount: (password: string) => api.delete('/auth/me', { data: { password } }),
};

// ── Demo mode (docs/design/demo-mode.md) ──────────────────────────────────
// Only a public demo instance answers enabled: true; login is 404 elsewhere.

export const demoApi = {
  /** Always answers, even with demo mode off. */
  status: () => api.get<DemoStatus>('/auth/demo'),
  /** Ends the current session and signs in as that seeded demo account. */
  login: (role: DemoRole) =>
    api.post<{ role: DemoRole; landing_path: string }>('/auth/demo/login', { role }),
};

// ── ORCID linking (SPEC-identity R4) ──────────────────────────────────────
// Starting a link is a browser navigation to orcidStartUrl()
// (src/lib/orcid.ts), not a request from here.

export const orcidApi = {
  /** Always answers, even with the feature off. */
  enabled: () => api.get<{ enabled: boolean }>('/auth/orcid/enabled'),
  unlink: () => api.delete('/auth/orcid'),
};

// ── Manuscripts ───────────────────────────────────────────────────────────

export type ManuscriptStatus = 'UPLOADED' | 'PROCESSING' | 'REVIEWED' | 'FAILED';
export type AIJobStatus = 'PENDING' | 'RUNNING' | 'SUCCESS' | 'FAILED' | 'CANCELLED';
export type AIJobType = 'METADATA_EXTRACT' | 'FULL_REVIEW' | 'TRIAGE' | 'REVIEWER_MATCH';

export interface AIJobRead {
  id: string;
  manuscript_id: string;
  job_type: AIJobType;
  status: AIJobStatus;
  provider?: string;
  model?: string;
  result?: ReviewResult;
  cost_tokens_input?: number;
  cost_tokens_output?: number;
  error_message?: string;
  created_at: string;
  updated_at: string;
}

export interface ReviewResult {
  title?: string;
  abstract?: string;
  keywords?: string[];
  authors?: { name: string; email?: string }[];
  summary?: {
    objective_methodology_findings: string;
    main_contribution: string;
  };
  detailed_evaluation?: {
    key_results: string;
    validity: string;
    originality_and_significance: string;
    data_and_methodology: string;
    statistics_and_uncertainty: string;
    conclusions: string;
    inflammatory_content: string;
    suggested_improvements: string;
    references: string;
    clarity_and_context: string;
    limitations_of_expertise: string;
  };
  scores?: {
    novelty: number;
    methodology: number;
    clarity: number;
    references_quality: number;
    significance: number;
    overall: number;
  };
  major_comments: string[];
  minor_comments: string[];
  required_revisions: string[];
  recommendation: 'accept' | 'minor_revision' | 'major_revision' | 'reject';
  recommendation_justification?: string;
  _provider?: string;
  _model?: string;
}

export interface ManuscriptRead {
  id: string;
  owner_id: string;
  title?: string;
  abstract?: string;
  original_filename: string;
  file_size_bytes?: number;
  status: ManuscriptStatus;
  created_at: string;
  updated_at: string;
}

export interface ManuscriptUpdate {
  title?: string;
  abstract?: string;
  keywords?: string[];
  authors?: { name: string; email?: string }[];
}

export interface ManuscriptDetail extends ManuscriptRead {
  ai_jobs: AIJobRead[];
  download_url?: string;
}

export interface ManuscriptList {
  items: ManuscriptRead[];
  total: number;
  skip: number;
  limit: number;
}

export interface StartReviewRequest {
  provider?: string;
  model?: string;
  guideline_text?: string;
  journal_id?: string;
  framework_id?: string;
}

export const manuscriptsApi = {
  upload: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return api.post<ManuscriptRead>('/manuscripts/upload', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  },
  list: (skip = 0, limit = 20) =>
    api.get<ManuscriptList>('/manuscripts/', { params: { skip, limit } }),
  get: (id: string) => api.get<ManuscriptDetail>(`/manuscripts/${id}`),
  startReview: (id: string, req?: StartReviewRequest) =>
    api.post<{ job_id: string; status: string; message: string }>(
      `/manuscripts/${id}/review`,
      req || {}
    ),
  extractMetadata: (id: string) =>
    api.post<{ job_id: string; status: string }>(`/manuscripts/${id}/extract-metadata`),
  update: (id: string, data: ManuscriptUpdate) =>
    api.put<ManuscriptRead>(`/manuscripts/${id}`, data),
};

// ── AI Providers (BYOK) ───────────────────────────────────────────────────

export interface AIProviderConfigRead {
  id: string;
  provider: string;
  base_url?: string;
  preferred_model?: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface AIProviderConfigCreate {
  provider: string;
  api_key: string;
  base_url?: string;
  preferred_model?: string;
}

export const aiProvidersApi = {
  list: () => api.get<{ items: AIProviderConfigRead[]; ai_enabled: boolean }>('/ai-providers/'),
  upsert: (data: AIProviderConfigCreate) =>
    api.post<AIProviderConfigRead>('/ai-providers/', data),
  delete: (id: string) => api.delete(`/ai-providers/${id}`),
  test: (id: string) =>
    api.post<{ status: string; provider: string; detail?: string }>(
      `/ai-providers/${id}/test`
    ),
};

// ── Journal AI keys and the AI ledger (SPEC-ai-gateway R3, R4) ────────────

export interface JournalAIProviderConfigRead {
  id: string;
  provider: string;
  base_url?: string | null;
  preferred_model?: string | null;
  is_active: boolean;
  is_default: boolean;
  /** Never the key; none for a short key */
  key_last4: string | null;
  created_at: string;
  updated_at: string;
}

export interface JournalAIProviderConfigCreate extends AIProviderConfigCreate {
  is_default?: boolean;
}

export const journalAIProvidersApi = {
  // JOURNAL_MANAGER or SUPER_ADMIN
  list: (journalId: string) =>
    api.get<{ items: JournalAIProviderConfigRead[] }>(`/journals/${journalId}/ai-providers`),
  add: (journalId: string, data: JournalAIProviderConfigCreate) =>
    api.post<JournalAIProviderConfigRead>(`/journals/${journalId}/ai-providers`, data),
  delete: (journalId: string, id: string) =>
    api.delete(`/journals/${journalId}/ai-providers/${id}`),
  test: (journalId: string, id: string) =>
    api.post<{ status: string; provider: string; detail?: string }>(
      `/journals/${journalId}/ai-providers/${id}/test`
    ),
  makeDefault: (journalId: string, id: string) =>
    api.post<JournalAIProviderConfigRead>(`/journals/${journalId}/ai-providers/${id}/default`),
};

export type AIRunStatus = 'SUCCEEDED' | 'FAILED' | 'REFUSED';
export type AIDisposition = 'PENDING' | 'KEPT' | 'EDITED' | 'DISCARDED';

/** Staff view of a journal's runs, and a user's view of their own. Never the output. */
export interface AIRunRead {
  id: string;
  created_at: string;
  assistant: string;
  journal_id: string | null;
  manuscript_id: string | null;
  version_id: string | null;
  input_file_id: string | null;
  audience: 'STAFF' | 'AUTHOR' | 'REVIEWER' | 'OWNER';
  requester_type: EventActorType;
  requester_id: string | null;
  job_id: string | null;
  provider: string | null;
  model: string | null;
  key_source: 'JOURNAL' | 'USER' | null;
  prompt_template_id: string | null;
  prompt_template_version: number | null;
  input_hash: string | null;
  status: AIRunStatus;
  reason: string | null;
  tokens_in: number | null;
  tokens_out: number | null;
  /** USD as a decimal string; null when the price table doesn't know the model */
  cost_usd: string | null;
  latency_ms: number | null;
  disposition: AIDisposition;
  disposition_by: string | null;
  disposition_at: string | null;
}

export interface AIRunMonthlyTotal {
  /** YYYY-MM, UTC */
  month: string;
  assistant: string;
  runs: number;
  tokens_in: number;
  tokens_out: number;
  /** Sum of the known costs */
  cost_usd: string;
  runs_without_cost: number;
}

export interface JournalAIRunPage {
  items: AIRunRead[];
  next_cursor: string | null;
  /** Over every run matching the filters, not only this page */
  totals: AIRunMonthlyTotal[];
}

export interface PreLedgerJob {
  job_id: string;
  manuscript_id: string;
  job_type: AIJobType;
  status: AIJobStatus;
  provider: string | null;
  model: string | null;
  tokens_in: number | null;
  tokens_out: number | null;
  created_at: string;
  before_ledger: true;
}

export interface MyAIRunPage {
  items: AIRunRead[];
  next_cursor: string | null;
  /** First page only */
  before_ledger: PreLedgerJob[];
}

export interface AIRunListParams {
  assistant?: string;
  manuscript_id?: string;
  status?: AIRunStatus;
  /** Inclusive, ISO datetime */
  from?: string;
  /** Exclusive, ISO datetime */
  to?: string;
  before?: string;
  limit?: number; // 1–100
}

export const aiRunsApi = {
  // JOURNAL_MANAGER, EDITOR_IN_CHIEF or SUPER_ADMIN
  listJournal: (journalId: string, params?: AIRunListParams) =>
    api.get<JournalAIRunPage>(`/journals/${journalId}/ai-runs`, { params }),
  listMine: (params?: { before?: string; limit?: number }) =>
    api.get<MyAIRunPage>('/ai-runs/mine', { params }),
};

// ── Journals ──────────────────────────────────────────────────────────────

export interface JournalRead {
  id: string;
  name: string;
  scope?: string;
  review_guidelines?: string;
}

export interface JournalCreate {
  name: string;
  scope?: string;
  review_guidelines?: string;
  /** Registered user who becomes the journal's first JOURNAL_MANAGER. */
  manager_email?: string;
}

export interface JournalUpdate {
  name?: string;
  scope?: string;
  review_guidelines?: string;
}

export interface MyJournal {
  journal: JournalRead;
  roles: JournalRole[];
}

export interface StaffMember {
  id: string;
  user: {
    id: string;
    full_name: string;
    email: string;
    affiliation?: string | null;
  };
  role: JournalRole;
  created_at: string;
}

export interface StaffCreate {
  email: string;
  role: JournalRole;
}

export const journalsApi = {
  list: () => api.get<JournalRead[]>('/journals'),
  mine: () => api.get<MyJournal[]>('/journals/mine'),
  get: (id: string) => api.get<JournalRead>(`/journals/${id}`),
  create: (data: JournalCreate) => api.post<JournalRead>('/journals', data),
  update: (id: string, data: JournalUpdate) => api.put<JournalRead>(`/journals/${id}`, data),
  delete: (id: string) => api.delete(`/journals/${id}`),
};

export const journalMembersApi = {
  list: (journalId: string) => api.get<StaffMember[]>(`/journals/${journalId}/members`),
  add: (journalId: string, data: StaffCreate) =>
    api.post<StaffMember>(`/journals/${journalId}/members`, data),
  remove: (journalId: string, membershipId: string) =>
    api.delete(`/journals/${journalId}/members/${membershipId}`),
};

// ── Journal settings (SPEC-journal-setup R6) ─────────────────────────────

export type BlindMode = 'SINGLE_BLIND' | 'DOUBLE_BLIND';

export interface JournalSettings {
  id: string;
  // Profile
  name: string;
  short_name: string;
  description: string | null;
  scope: string | null;
  review_guidelines: string | null;
  publisher: string | null;
  issn_print: string | null;
  issn_online: string | null;
  contact_email: string | null;
  author_guidelines: string | null;
  // Languages and license
  primary_language: string | null;
  other_languages: string[];
  default_license: string | null;
  // Review
  blind_mode: BlindMode;
  reviewers_per_paper: number;
  review_days: number;
  allow_suggested_reviewers: boolean;
  require_coauthor_confirmation: boolean;
  open_for_submissions: boolean;
  // AI policy
  ai_enabled: boolean;
  allowed_assistants: string[];
  allowed_providers: string[];
  ai_local_only: boolean;
  author_disclosure_required: boolean;
  author_consent_required: boolean;
  site_template: SiteTemplate;
  site_font: SiteFont;
  site_accent: string | null;
  custom_domain: string | null;
}

/** PATCH body: only the fields sent change. */
export type JournalSettingsUpdate = Partial<Omit<JournalSettings, 'id'>>;

export interface JournalCatalog {
  languages: { tag: string; name: string }[];
  licenses: { id: string; name: string; url: string }[];
  assistants: { id: string; name: string }[];
  providers: string[];
  required_to_open: string[];
}

/** GET /public/journals: a journal open for submissions. */
export interface OpenJournal {
  name: string;
  short_name: string;
  description: string | null;
  publisher: string | null;
}

/** GET /public/journals/{short_name}: what anyone may see (no sign-in). */
export interface PublicJournal {
  name: string;
  short_name: string;
  description: string | null;
  scope: string | null;
  publisher: string | null;
  issn_print: string | null;
  issn_online: string | null;
  contact_email: string | null;
  author_guidelines: string | null;
  primary_language: string | null;
  other_languages: string[];
  license: { id: string; name: string; url: string } | null;
  blind_mode: BlindMode;
  review_days: number;
  ai_policy: {
    ai_enabled: boolean;
    assistants: { id: string; name: string }[];
    local_only: boolean;
    providers: string[];
    author_disclosure_required: boolean;
    author_consent_required: boolean;
    summary: string[];
  };
  open_for_submissions: boolean;
  site: PublicSite;
  board: PublicBoardMember[];
  indexers: PublicIndexer[];
  custom_domain: string | null;
  has_issues: boolean;
  /** The install's publisher; null when it has no name or the journal names another. */
  published_by: Pick<Publisher, 'home_page' | 'logo'> & { name: string } | null;
  /** APC prices and how to pay; null when the journal hasn't set them. */
  apc: import('./apc').ApcSettings | null;
}

// ── Journal public site (SPEC-journal-setup R8, R9) ───────────────────────

export type SiteTemplate = 'CLASSIC' | 'COVER' | 'MINIMAL';
export type SiteFont = 'NEWSREADER_INTER' | 'SOURCE_SERIF_SANS' | 'CRIMSON_ATKINSON' | 'PLEX_SERIF_SANS';
export type AssetKind = 'LOGO' | 'COVER' | 'BOARD_PHOTO' | 'INDEXER_LOGO';

/** `url` is a path on the API; prefix it with API_URL (see assetSrc). */
export interface PublicImage {
  url: string;
  width: number;
  height: number;
}

export interface PublicSite {
  template: SiteTemplate;
  font: SiteFont;
  accent: string | null;
  logo: PublicImage | null;
  cover: PublicImage | null;
}

export interface PublicBoardMember {
  name: string;
  title: string | null;
  affiliation: string | null;
  orcid_ref: string | null;
  photo: PublicImage | null;
}

/** An "Indexed in" badge: the logo links to the journal's profile there. */
export interface PublicIndexer {
  name: string;
  url: string;
  logo: PublicImage | null;
  /** Live badge image hotlinked from an allowed provider (see badge-embed). */
  badge_url: string | null;
}

export interface Indexer extends PublicIndexer {
  id: string;
  logo_asset_id: string | null;
  position: number;
}

export interface IndexerWrite {
  name: string;
  url: string;
  logo_asset_id?: string | null;
  badge_url?: string | null;
}

export interface SiteAsset extends PublicImage {
  id: string;
  kind: AssetKind;
}

export interface BoardMember extends PublicBoardMember {
  id: string;
  photo_asset_id: string | null;
  position: number;
}

export interface BoardMemberWrite {
  name: string;
  title?: string | null;
  affiliation?: string | null;
  orcid_ref?: string | null;
  photo_asset_id?: string | null;
}

export interface SiteView {
  logo: SiteAsset | null;
  cover: SiteAsset | null;
  board: BoardMember[];
  indexers: Indexer[];
}

export const publicJournalsApi = {
  listOpen: () => api.get<OpenJournal[]>('/public/journals'),
  get: (shortName: string) => api.get<PublicJournal>(`/public/journals/${encodeURIComponent(shortName)}`),
};

export type HomePage = 'MARKETING' | 'PORTAL';

/** The publisher behind this install (GET/PATCH /admin/publisher). */
export interface Publisher {
  name: string | null;
  about: string | null;
  contact_email: string | null;
  website_url: string | null;
  address: string | null;
  /** Digits with the country code, for a wa.me link. */
  whatsapp: string | null;
  accent: string | null;
  home_page: HomePage;
  logo: PublicImage | null;
  /** The photo behind the name on the portal. */
  cover: PublicImage | null;
}

export type PublisherImage = 'logo' | 'cover';

export interface PortalJournal {
  name: string;
  short_name: string;
  description: string | null;
  open_for_submissions: boolean;
  custom_domain: string | null;
  logo: PublicImage | null;
}

/** GET /public/publisher: the portal, with every journal on the install. */
export interface PublicPublisher extends Publisher {
  journals: PortalJournal[];
}

/** PATCH body: only the fields sent change; null or '' clears one. */
export type PublisherUpdate = Partial<Omit<Publisher, PublisherImage>>;

export const publisherApi = {
  get: () => api.get<Publisher>('/admin/publisher'),
  update: (data: PublisherUpdate) => api.patch<Publisher>('/admin/publisher', data),
  uploadImage: (name: PublisherImage, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return api.post<Publisher>(`/admin/publisher/${name}`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  },
  removeImage: (name: PublisherImage) => api.delete<Publisher>(`/admin/publisher/${name}`),
};

export const journalSiteApi = {
  get: (journalId: string) => api.get<SiteView>(`/journals/${journalId}/site`),
  upload: (journalId: string, kind: AssetKind, file: File, onProgress?: (pct: number) => void) => {
    const form = new FormData();
    form.append('kind', kind);
    form.append('file', file);
    return api.post<SiteAsset>(`/journals/${journalId}/assets`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      onUploadProgress: (e) => e.total && onProgress?.(Math.round((e.loaded / e.total) * 100)),
    });
  },
  removeAsset: (journalId: string, assetId: string) => api.delete(`/journals/${journalId}/assets/${assetId}`),
  addMember: (journalId: string, data: BoardMemberWrite) =>
    api.post<SiteView>(`/journals/${journalId}/board`, data),
  updateMember: (journalId: string, memberId: string, data: BoardMemberWrite) =>
    api.put<SiteView>(`/journals/${journalId}/board/${memberId}`, data),
  removeMember: (journalId: string, memberId: string) =>
    api.delete<SiteView>(`/journals/${journalId}/board/${memberId}`),
  reorder: (journalId: string, ids: string[]) => api.put<SiteView>(`/journals/${journalId}/board/order`, { ids }),
  addIndexer: (journalId: string, data: IndexerWrite) =>
    api.post<SiteView>(`/journals/${journalId}/indexers`, data),
  updateIndexer: (journalId: string, indexerId: string, data: IndexerWrite) =>
    api.put<SiteView>(`/journals/${journalId}/indexers/${indexerId}`, data),
  removeIndexer: (journalId: string, indexerId: string) =>
    api.delete<SiteView>(`/journals/${journalId}/indexers/${indexerId}`),
  reorderIndexers: (journalId: string, ids: string[]) =>
    api.put<SiteView>(`/journals/${journalId}/indexers/order`, { ids }),
};

export const journalSettingsApi = {
  catalog: () => api.get<JournalCatalog>('/journal-setup/catalog'),
  get: (journalId: string) => api.get<JournalSettings>(`/journals/${journalId}/settings`),
  update: (journalId: string, data: JournalSettingsUpdate) =>
    api.patch<JournalSettings>(`/journals/${journalId}/settings`, data),
};

// ── Event log (SPEC-events R6) ────────────────────────────────────────────

export type EventActorType = 'USER' | 'SYSTEM' | 'AGENT';

export interface EventActor {
  type: EventActorType;
  id: string | null;
  /** Resolved when the response is built; null for SYSTEM and AGENT */
  name: string | null;
}

export interface JournalEvent {
  id: string;
  seq: number;
  type: string;
  occurred_at: string;
  journal_id: string | null;
  manuscript_id: string | null;
  actor: EventActor;
  /** Ids and listed values only */
  payload: Record<string, unknown>;
  /** Payload key -> name, for user-id keys */
  payload_names: Record<string, string>;
}

export interface EventPage {
  items: JournalEvent[];
  /** Pass as `before` for the next page; null on the last page */
  next_cursor: number | null;
}

export interface EventListParams {
  /** Type prefix, e.g. "journal_access.membership" */
  type?: string;
  manuscript_id?: string;
  actor_id?: string;
  from?: string;
  to?: string;
  before?: number;
  limit?: number; // 1–100
}

export const eventsApi = {
  // JOURNAL_MANAGER, EDITOR_IN_CHIEF or SUPER_ADMIN
  listJournal: (journalId: string, params?: EventListParams) =>
    api.get<EventPage>(`/journals/${journalId}/events`, { params }),
};

// ── Notifications ─────────────────────────────────────────────────────────

export interface NotificationRead {
  id: string;
  type: string;
  subject: string;
  body_text: string;
  link_path: string | null;
  journal_id: string | null;
  read_at: string | null;
  created_at: string;
}

export interface NotificationListParams {
  unread_only?: boolean;
  limit?: number; // 1–50
  before?: string; // id of the last notification on the previous page
}

export type EmailStatus = 'PENDING' | 'SENT' | 'FAILED' | 'SKIPPED';

export interface EmailStatusRead {
  notification_id: string;
  email_status: EmailStatus;
  email_last_error?: string | null;
}

/** The mail server in use. The password itself is never returned. */
export interface MailSettings {
  source: 'SETTINGS' | 'ENV' | 'NONE';
  locked: boolean;
  host: string;
  port: number;
  security: 'starttls' | 'ssl' | 'none';
  username: string;
  password_set: boolean;
  mail_from: string;
  mail_from_name: string;
}

/** A blank password keeps the stored one. */
export type MailSettingsInput = Omit<MailSettings, 'source' | 'locked' | 'password_set'> & { password: string };

// SUPER_ADMIN only
export const mailSettingsApi = {
  get: () => api.get<MailSettings>('/admin/mail-settings'),
  save: (body: MailSettingsInput) => api.put<MailSettings>('/admin/mail-settings', body),
  /** Back to the environment's values. */
  reset: () => api.delete<MailSettings>('/admin/mail-settings'),
};

export const notificationsApi = {
  list: (params?: NotificationListParams) =>
    api.get<NotificationRead[]>('/notifications', { params }),
  unreadCount: () => api.get<{ count: number }>('/notifications/unread-count'),
  markRead: (id: string) => api.post(`/notifications/${id}/read`),
  markAllRead: () => api.post('/notifications/read-all'),
  // SUPER_ADMIN only
  sendTestEmail: () => api.post<EmailStatusRead>('/admin/notifications/test-email'),
  emailStatus: (id: string) => api.get<EmailStatusRead>(`/admin/notifications/${id}`),
};

// ── Knowledge Base ────────────────────────────────────────────────────────

export interface KBDocumentRead {
  id: string;
  name: string;
  description?: string;
  source_type: string;
  chunk_count: number;
  is_active: boolean;
  created_at: string;
}

export interface KBUploadResponse {
  id: string;
  name: string;
  chunk_count: number;
  message: string;
}

export const kbApi = {
  upload: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return api.post<KBUploadResponse>('/kb/', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  },
  list: () => api.get<{ items: KBDocumentRead[]; total: number }>('/kb/'),
  get: (id: string) => api.get<KBDocumentRead>(`/kb/${id}`),
  delete: (id: string) => api.delete(`/kb/${id}`),
};

// ── Domain Frameworks ─────────────────────────────────────────────────────

export interface CriterionRead {
  id: string;
  label: string;
  description?: string;
  severity: 'major' | 'minor' | 'informational';
  sort_order: number;
}

export interface CriterionCreate {
  label: string;
  description?: string;
  severity: 'major' | 'minor' | 'informational';
  sort_order?: number;
}

export interface FrameworkRead {
  id: string;
  name: string;
  description?: string;
  reference_standard?: string;
  created_by?: string;
  criteria: CriterionRead[];
  created_at: string;
}

export interface FrameworkCreate {
  name: string;
  description?: string;
  reference_standard?: string;
  criteria?: CriterionCreate[];
}

export interface FrameworkUpdate {
  name?: string;
  description?: string;
  reference_standard?: string;
}

export const domainFrameworksApi = {
  list: () => api.get<FrameworkRead[]>('/domain-frameworks/'),
  get: (id: string) => api.get<FrameworkRead>(`/domain-frameworks/${id}`),
  create: (data: FrameworkCreate) => api.post<FrameworkRead>('/domain-frameworks/', data),
  update: (id: string, data: FrameworkUpdate) =>
    api.put<FrameworkRead>(`/domain-frameworks/${id}`, data),
  delete: (id: string) => api.delete(`/domain-frameworks/${id}`),
  addCriterion: (frameworkId: string, data: CriterionCreate) =>
    api.post<CriterionRead>(`/domain-frameworks/${frameworkId}/criteria`, data),
  deleteCriterion: (frameworkId: string, criterionId: string) =>
    api.delete(`/domain-frameworks/${frameworkId}/criteria/${criterionId}`),
  exportFramework: (id: string) => api.get<object>(`/domain-frameworks/${id}/export`),
  importFramework: (data: FrameworkCreate) =>
    api.post<FrameworkRead>('/domain-frameworks/import', data),
};

// ── Review Actions (HITL) ─────────────────────────────────────────────────

export type CommentStatus = 'pending' | 'accepted' | 'rejected' | 'edited';
export type CommentType = 'major' | 'minor' | 'suggestion' | 'strength' | 'compliance';

export interface ReviewCommentRead {
  id: string;
  manuscript_id: string;
  job_id?: string;
  agent_name?: string;
  comment_type: CommentType;
  section?: string;
  content: string;
  evidence_quote?: string;
  severity?: string;
  is_actionable: boolean;
  status: CommentStatus;
  reviewer_note?: string;
  created_at: string;
}

export interface UpdateCommentRequest {
  status?: CommentStatus;
  reviewer_note?: string;
  content?: string;
}

export interface ReviewerMemoryRead {
  id: string;
  memory_type: string;
  content: string;
  tags?: string[];
  importance: number;
  created_at: string;
}

export type ExportFormat = 'docx' | 'pdf' | 'markdown' | 'json';

export const reviewActionsApi = {
  listComments: (manuscriptId: string, filters?: {
    agent_name?: string;
    comment_type?: string;
    status?: string;
  }) =>
    api.get<ReviewCommentRead[]>(`/review-actions/comments/${manuscriptId}`, {
      params: filters,
    }),
  updateComment: (commentId: string, data: UpdateCommentRequest) =>
    api.patch<ReviewCommentRead>(`/review-actions/comments/${commentId}`, data),
  exportReview: (manuscriptId: string, format: ExportFormat = 'docx') =>
    api.post(
      `/review-actions/export/${manuscriptId}`,
      {},
      { params: { format }, responseType: 'blob' }
    ),
  listMemory: (memory_type?: string) =>
    api.get<ReviewerMemoryRead[]>('/review-actions/memory', { params: { memory_type } }),
  deleteMemory: (id: string) => api.delete(`/review-actions/memory/${id}`),
};
