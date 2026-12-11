/** Small translation helpers shared by pages (tasks/web-i18n). */
import { useFormatter, useTranslations } from 'next-intl';
import { dueDays } from '@/lib/reviewer';
import { dateFormatters } from './dates';

/** An editorial state's name (states.<STATE>), or the state itself when it has none yet. */
export function useStateLabel(): (state: string) => string {
  const t = useTranslations('states');
  return (state) => (t.has(state) ? t(state) : state);
}

/** "Due in 3 days", "Due today", "4 days overdue" (reviews.due, reviews.overdue); empty without a date. */
export function useDueLabel(): (dueAt: string | null) => string {
  const t = useTranslations('reviews');
  return (dueAt) => {
    const days = dueDays(dueAt);
    if (days === null) return '';
    return days >= 0 ? t('due', { days }) : t('overdue', { days: -days });
  };
}

/** An editorial state's name in staff wording (editorial.states.<STATE>: "Returned to the author"). */
export function useStaffStateLabel(): (state: string) => string {
  const t = useTranslations('editorial.states');
  return (state) => (t.has(state) ? t(state) : state);
}

/** A reviewer's recommendation (peerReview.recommendations.<id>), "No recommendation yet" for none. */
export function useRecommendationLabel(): (id: string | null) => string {
  const t = useTranslations('peerReview.recommendations');
  return (id) => (id === null ? t('none') : t.has(id) ? t(id) : id);
}

/** A decision type's name (decisions.types.<ID>: "Major revision"), or the id when it has none. */
export function useDecisionTypeLabel(): (id: string) => string {
  const t = useTranslations('decisions.types');
  return (id) => (t.has(id) ? t(id) : id);
}

/** Dates and numbers in the page's locale and time zone (tasks/web-i18n L9): see dates.ts. */
export function useDates() {
  return dateFormatters(useFormatter());
}
