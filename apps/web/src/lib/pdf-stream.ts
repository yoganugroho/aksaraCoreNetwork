/** Streams a PDF from the API to the reader (SPEC-publishing R7). No imports, so tests load it directly. */

/** The only upstream headers a reader needs. */
const PASSED = ['content-type', 'content-disposition', 'content-length', 'cache-control'];

const REFUSED: Record<number, string> = {
  410: 'This article was withdrawn.',
  429: 'Too many requests. Wait a minute and try again.',
};

export async function streamPdf(request: Request, url: string): Promise<Response> {
  // The API limits downloads per address: pass on the reader's, or every
  // reader would share this server's.
  const reader = request.headers.get('x-forwarded-for');
  const upstream = await fetch(url, {
    cache: 'no-store',
    headers: reader ? { 'x-forwarded-for': reader } : {},
  });
  if (!upstream.ok || !upstream.body) {
    const status = upstream.status in REFUSED ? upstream.status : 404;
    return new Response(REFUSED[status] ?? 'Not found.', {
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
