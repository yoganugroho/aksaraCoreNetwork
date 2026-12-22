/**
 * Installed language packs, as the API serves them (tasks/web-i18n L3:
 * `GET /i18n/packs/{locale}`). Used from the request config, on the server. Cached for five minutes: a pack
 * changes when a super admin installs a new version, not per visitor.
 * Anything but a pack (404 before L3, an error) means "not installed", and
 * the page stays English.
 */
import { SERVER_API_URL } from '@/lib/server-url';
import type { Messages } from './messages';

export async function getLanguagePack(locale: string): Promise<Messages | null> {
  try {
    const response = await fetch(`${SERVER_API_URL}/i18n/packs/${encodeURIComponent(locale)}`, {
      next: { revalidate: 300 },
    });
    if (!response.ok) return null;
    const body = (await response.json()) as { messages?: Messages };
    return body.messages && typeof body.messages === 'object' ? body.messages : null;
  } catch (error) {
    console.error(`Language pack ${locale} couldn't be loaded`, error);
    return null;
  }
}
