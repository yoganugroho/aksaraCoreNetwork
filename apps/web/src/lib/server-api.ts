import { unstable_cache } from 'next/cache';
import { cookies } from 'next/headers';
import type { ManuscriptList, ManuscriptDetail, PublicJournal, PublicPublisher, UserMe } from './api';
import type { PublicArticle, PublicIssue } from './article-meta';
import { DEMO_DISABLED, type DemoStatus } from './demo';

export interface PublicIssueRow extends PublicIssue {
  article_count: number;
}

export interface TocArticle {
  id: string;
  status: 'PUBLISHED' | 'WITHDRAWN';
  title: string | null;
  authors: string[];
  article_type: string | null;
  doi: string | null;
  first_page: string | null;
  last_page: string | null;
  article_number: string | null;
}

export interface PublicToc extends PublicIssue {
  articles: TocArticle[];
}

export interface Tombstone {
  id: string;
  status: 'WITHDRAWN';
  title: string | null;
  authors: string[];
  doi: string | null;
  journal: PublicArticle['journal'];
  issue: PublicIssue;
  published_at: string | null;
  withdrawn_at: string | null;
  withdrawn_reason: string | null;
}

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

/**
 * Fetch wrapper for Next.js Server Components.
 * Automatically extracts the `access_token` from incoming cookies 
 * and forwards it to the backend to maintain authenticated state during SSR.
 */
export async function serverFetch<T>(
  endpoint: string,
  options: RequestInit = {}
): Promise<T> {
  const cookieStore = await cookies();
  const accessToken = cookieStore.get('access_token')?.value;

  const headers = new Headers(options.headers);
  headers.set('Content-Type', 'application/json');
  
  if (accessToken) {
    // Forward the token as a cookie, since the FastAPI backend 
    // expects it in the 'access_token' cookie.
    headers.set('Cookie', `access_token=${accessToken}`);
  }

  const url = `${API_URL}${endpoint}`;
  
  const response = await fetch(url, {
    ...options,
    headers,
  });

  if (!response.ok) {
    if (response.status === 401) {
      // In a Server Component, if we get a 401, the user's access token is invalid.
      // Handling refresh here is difficult because we cannot easily set a new cookie
      // on the client response from a generic fetch block without exposing headers.
      // It's best practice to let Next.js Middleware handle token rotation before SSR.
      throw new Error('Unauthorized');
    }
    
    // Attempt to parse detail from FastAPI
    let errorMessage = `HTTP Error ${response.status}`;
    try {
      const errorData = await response.json();
      errorMessage = errorData.detail || errorMessage;
    } catch {
      // Ignore JSON parse errors for non-JSON responses
    }
    
    throw new Error(errorMessage);
  }

  return response.json();
}

// ── Domain-Specific Server Fetchers ───────────────────────────────────────

/**
 * The public journal profile, or null for an unknown short name. No cookies:
 * the page is the same for everyone. Cached for a minute, because every
 * visitor's request reaches the API from this server's address, and the
 * public endpoint is rate-limited per address.
 */
export async function getPublicJournal(shortName: string): Promise<PublicJournal | null> {
  const response = await fetch(`${API_URL}/public/journals/${encodeURIComponent(shortName)}`, {
    next: { revalidate: 60 },
  });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`HTTP Error ${response.status}`);
  return response.json();
}

/**
 * The publisher portal (profile and every journal), cached for a minute. Null
 * when the API can't be reached: `/` then keeps the Aksara page.
 */
export async function getPublisher(): Promise<PublicPublisher | null> {
  try {
    const response = await fetch(`${API_URL}/public/publisher`, {
      next: { revalidate: 60 },
      signal: AbortSignal.timeout(2000),
    });
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

/**
 * Whether this instance is a public demo (docs/design/demo-mode.md §6.1).
 * Same for every visitor, so cached for a minute like getPublicJournal. Any
 * failure, a slow API included, means no demo UI: the standard pages render.
 */
export async function getDemoStatus(): Promise<DemoStatus> {
  try {
    const response = await fetch(`${API_URL}/auth/demo`, {
      next: { revalidate: 60 },
      signal: AbortSignal.timeout(2000),
    });
    if (!response.ok) return DEMO_DISABLED;
    const status: DemoStatus = await response.json();
    return status.enabled ? status : DEMO_DISABLED;
  } catch {
    return DEMO_DISABLED;
  }
}

/** The journal served on a custom domain (SPEC-journal-setup R10). */
export async function getPublicJournalByDomain(host: string): Promise<PublicJournal | null> {
  const response = await fetch(`${API_URL}/public/journals/by-domain/${encodeURIComponent(host)}`, {
    next: { revalidate: 60 },
  });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`HTTP Error ${response.status}`);
  return response.json();
}

// ── Published issues and articles (SPEC-publishing R6; task PB7) ────────────
// No cookies, cached for a minute, for the same reason as the journal above.

export async function getPublicIssues(shortName: string): Promise<PublicIssueRow[] | null> {
  const response = await fetch(`${API_URL}/public/journals/${encodeURIComponent(shortName)}/issues`, {
    next: { revalidate: 60 },
  });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`HTTP Error ${response.status}`);
  return response.json();
}

export async function getPublicToc(shortName: string, issueId: string): Promise<PublicToc | null> {
  const response = await fetch(
    `${API_URL}/public/journals/${encodeURIComponent(shortName)}/issues/${encodeURIComponent(issueId)}`,
    { next: { revalidate: 60 } },
  );
  if (response.status === 404 || response.status === 422) return null;
  if (!response.ok) throw new Error(`HTTP Error ${response.status}`);
  return response.json();
}

export type ArticleResult =
  | { kind: 'article'; article: PublicArticle }
  | { kind: 'withdrawn'; tombstone: Tombstone };

async function fetchPublicArticle(shortName: string, articleId: string): Promise<ArticleResult | null> {
  const response = await fetch(
    `${API_URL}/public/journals/${encodeURIComponent(shortName)}/articles/${encodeURIComponent(articleId)}`,
    { cache: 'no-store' },
  );
  if (response.status === 404 || response.status === 422) return null;
  if (response.status === 410) return { kind: 'withdrawn', tombstone: (await response.json()).tombstone };
  if (!response.ok) throw new Error(`HTTP Error ${response.status}`);
  return { kind: 'article', article: await response.json() };
}

/**
 * A published article, a withdrawn one's tombstone (410), or null (404),
 * cached for a minute. The parsed result is cached, not the response:
 * fetch's own cache keeps the last 200 when a revalidation answers 410, so a
 * withdrawn article would stay on its page (found 2026-11-18).
 */
export const getPublicArticle = unstable_cache(fetchPublicArticle, ['public-article'], { revalidate: 60 });

/** Where the API serves the PDF; the web route streams it from here. */
export function publicPdfUrl(shortName: string, articleId: string): string {
  return `${API_URL}/public/journals/${encodeURIComponent(shortName)}/articles/${encodeURIComponent(articleId)}/pdf`;
}

export const serverApi = {
  manuscripts: {
    list: (skip = 0, limit = 20) => 
      serverFetch<ManuscriptList>(`/manuscripts/?skip=${skip}&limit=${limit}`, { cache: 'no-store' }),
    get: (id: string) => 
      serverFetch<ManuscriptDetail>(`/manuscripts/${id}`, { cache: 'no-store' }),
  },
  auth: {
    me: () => serverFetch<UserMe>('/auth/me', { cache: 'no-store' }),
  }
};
