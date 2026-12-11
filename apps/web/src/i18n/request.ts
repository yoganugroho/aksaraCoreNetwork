/**
 * The interface language of one request (tasks/web-i18n), read by next-intl
 * (`next-intl/plugin` finds this file). There is no locale in the URL: public
 * article addresses are what DOIs point at.
 *
 * A journal's public pages are in the journal's primary language (L2), every
 * other page in the person's own choice (L4), each when that pack is
 * installed. Anything else, and any key a pack lacks, is English.
 */
import { cookies, headers } from 'next/headers';
import { getRequestConfig } from 'next-intl/server';
import { IntlErrorCode } from 'next-intl';
import en from '../../messages/en.json';
import { getPublicJournal, getPublicJournalByDomain } from '@/lib/server-api';
import {
  DEFAULT_LOCALE,
  JOURNAL_HEADER,
  SITE_HOST_HEADER,
  TIME_ZONE_COOKIE,
  UI_LANGUAGE_COOKIE,
  chooseLocale,
  chooseTimeZone,
} from './locale';
import { withFallback, type Messages } from './messages';
import { getLanguagePack } from './packs';

/** The language a journal's public pages are written in on its pages;
 * elsewhere the person's own choice (the cookie AuthContext keeps in step
 * with their account). */
async function wantedLanguage(): Promise<string | null> {
  const h = await headers();
  const short = h.get(JOURNAL_HEADER);
  const host = h.get(SITE_HOST_HEADER);
  if (!short && !host) return (await cookies()).get(UI_LANGUAGE_COOKIE)?.value ?? null;
  try {
    const journal = short
      ? await getPublicJournal(short)
      : host
        ? await getPublicJournalByDomain(host)
        : null;
    return journal?.primary_language ?? null;
  } catch {
    return null; // the page itself reports an API it can't reach
  }
}

export default getRequestConfig(async () => {
  const wanted = await wantedLanguage();
  const packs = new Map<string, Messages>();
  for (const tag of wanted ? [wanted, wanted.split('-')[0]] : []) {
    if (tag === DEFAULT_LOCALE || packs.has(tag)) continue;
    const pack = await getLanguagePack(tag);
    if (pack) packs.set(tag, pack);
  }
  const locale = chooseLocale(wanted, (tag) => packs.has(tag));
  return {
    locale,
    // One zone for the server and the browser, so dates hydrate alike (L9)
    timeZone: chooseTimeZone((await cookies()).get(TIME_ZONE_COOKIE)?.value),
    messages: withFallback(en as Messages, packs.get(locale)),
    onError(error) {
      // Missing keys can't happen with English underneath; anything else is a
      // message the code formats wrongly: log it, never break the page.
      if (error.code !== IntlErrorCode.MISSING_MESSAGE) console.error(error);
    },
  };
});
