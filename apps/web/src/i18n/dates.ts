/**
 * Dates and numbers in the page's locale and time zone (tasks/web-i18n L9),
 * through next-intl's formatter, so the server and the browser agree (both
 * use the request config's time zone). `useDates()` in a component,
 * `dateFormatters(await getFormatter())` on the server. No React here, so
 * tests run it with next-intl's createFormatter.
 */

import type { createFormatter } from 'next-intl';

/** next-intl's formatter: useFormatter(), getFormatter() and createFormatter() all give one. */
type Formatter = ReturnType<typeof createFormatter>;

type When = string | Date | null | undefined;

const at = (value: string | Date) => (typeof value === 'string' ? new Date(value) : value);

export function dateFormatters(format: Formatter) {
  return {
    /** "19 Nov 2026"; "—" for none */
    day: (value: When) => (value ? format.dateTime(at(value), { dateStyle: 'medium' }) : '—'),
    /** "19 November 2026"; "" for none */
    longDay: (value: When) => (value ? format.dateTime(at(value), { dateStyle: 'long' }) : ''),
    /** "19 Nov 2026, 14:05"; "—" for none */
    dateTime: (value: When) => (value ? format.dateTime(at(value), { dateStyle: 'medium', timeStyle: 'short' }) : '—'),
    /** "5 minutes ago", against `now`; a time ahead of the clock (skew) reads as now */
    relative: (value: string | Date, now: Date = new Date()) => {
      const when = at(value);
      return format.relativeTime(when > now ? now : when, now);
    },
    /** "November 2026" for the first of a month; months are UTC on the API */
    month: (start: Date) => format.dateTime(start, { month: 'long', year: 'numeric', timeZone: 'UTC' }),
    /** "12,345" */
    number: (value: number) => format.number(value),
    /** "1.5" */
    oneDecimal: (value: number) => format.number(value, { minimumFractionDigits: 1, maximumFractionDigits: 1 }),
    /** "$0.0100": an AI run's cost, in US dollars to four places */
    usd: (value: number) =>
      format.number(value, { style: 'currency', currency: 'USD', minimumFractionDigits: 4, maximumFractionDigits: 4 }),
  };
}
