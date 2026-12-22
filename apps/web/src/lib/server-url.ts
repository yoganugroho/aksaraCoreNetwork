/**
 * Where the web server itself reaches the API. In Docker that is the API's
 * container (API_INTERNAL_URL), not its public address, which would send every
 * server-side call out to the internet and back. Read when the server starts.
 * Anything the browser opens keeps using API_URL (src/lib/api.ts).
 */
export const SERVER_API_URL =
  process.env.API_INTERNAL_URL || process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
