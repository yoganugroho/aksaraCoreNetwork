/**
 * Content-Security-Policy builder, used by next.config.ts.
 *
 * The API (axios + SSE EventSource) and the PDF preview (presigned
 * storage URL in an iframe) live on other origins, so they must be
 * allowed explicitly: with only `default-src 'self'` the browser blocks
 * every API call, the job stream and the preview.
 *
 * Kept free of Next/React imports so `node --test` can load it directly.
 */

export interface CspOptions {
  apiUrl: string;
  storageUrl?: string;
  /** Extra image hosts (https://host), e.g. hotlinked indexing badges. */
  imgHosts?: readonly string[];
  isDev: boolean;
}

function originOf(url: string | undefined): string | null {
  if (!url) return null;
  try {
    return new URL(url).origin;
  } catch {
    return null;
  }
}

export function buildCsp({ apiUrl, storageUrl, imgHosts = [], isDev }: CspOptions): string {
  const api = originOf(apiUrl);
  const storage = originOf(storageUrl);

  const directives: string[] = [
    "default-src 'self'",
    // React needs eval only in development (debug stack reconstruction)
    `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ''}`,
    "style-src 'self' 'unsafe-inline'",
    // Journal branding images are served by the API (SPEC-journal-setup R8)
    ['img-src', "'self'", 'blob:', 'data:', api, ...imgHosts].filter(Boolean).join(' '),
    "font-src 'self' data:",
    ['connect-src', "'self'", api].filter(Boolean).join(' '),
    // blob: the reviewer portal shows the review copy from a fetched blob (peer-review P9)
    ['frame-src', "'self'", 'blob:', storage].filter(Boolean).join(' '),
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ];
  // Would rewrite http://localhost:8000 to https:// and break local dev
  if (!isDev) directives.push('upgrade-insecure-requests');

  return directives.join('; ') + ';';
}
