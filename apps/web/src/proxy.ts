import { NextResponse, type NextRequest } from 'next/server';
import { journalHeaders } from '@/i18n/locale';
import { decide, hostnameOf } from '@/lib/site-host';

/** Serve a journal's public pages on its own domain; send everything else to the platform. */
export function proxy(request: NextRequest) {
  const host = hostnameOf(request.headers.get('x-forwarded-host') ?? request.headers.get('host'));
  const { pathname, search } = request.nextUrl;
  const d = decide(host, pathname, process.env.NEXT_PUBLIC_APP_URL);
  if (d.kind === 'to-platform') return NextResponse.redirect(`${d.redirect}${search}`);
  // Which journal a public page belongs to, for its interface language
  const forward = new Headers(
    journalHeaders(Object.fromEntries(request.headers), pathname, d.kind === 'journal-home' ? host : null),
  );
  if (d.kind === 'journal-home') {
    return NextResponse.rewrite(new URL(d.rewrite, request.url), { request: { headers: forward } });
  }
  return NextResponse.next({ request: { headers: forward } });
}

export const config = {
  // Skip Next's own assets and any file with an extension (favicon, images).
  matcher: ['/((?!_next/|.*\\.[a-zA-Z0-9]+$).*)'],
};
