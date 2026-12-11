import { publicPdfUrl } from '@/lib/server-api';

/**
 * The article's PDF under its own path on our domain (SPEC-publishing R7;
 * decision 4), so `citation_pdf_url` is stable and indexable. Streams what
 * the API streams; passes on only the headers a reader needs.
 */
const PASSED = ['content-type', 'content-disposition', 'content-length', 'cache-control'];

export async function GET(_request: Request, { params }: { params: Promise<{ shortName: string; articleId: string }> }) {
  const { shortName, articleId } = await params;
  const upstream = await fetch(publicPdfUrl(shortName, articleId), { cache: 'no-store' });
  if (!upstream.ok || !upstream.body) {
    const status = upstream.status === 410 ? 410 : 404;
    return new Response(status === 410 ? 'This article was withdrawn.' : 'Not found.', {
      status,
      headers: { 'content-type': 'text/plain; charset=utf-8' },
    });
  }
  const headers = new Headers({ 'x-content-type-options': 'nosniff' });
  for (const name of PASSED) {
    const value = upstream.headers.get(name);
    if (value) headers.set(name, value);
  }
  return new Response(upstream.body, { status: 200, headers });
}
