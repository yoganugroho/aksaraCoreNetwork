import { streamPdf } from '@/lib/pdf-stream';
import { publicPdfUrl } from '@/lib/server-api';

/**
 * The article's PDF under its own path on our domain (SPEC-publishing R7;
 * decision 4), so `citation_pdf_url` is stable and indexable. Streams what
 * the API streams; passes on only the headers a reader needs.
 */
export async function GET(request: Request, { params }: { params: Promise<{ shortName: string; articleId: string }> }) {
  const { shortName, articleId } = await params;
  return streamPdf(request, publicPdfUrl(shortName, articleId));
}
