import Link from 'next/link';
import { useTranslations } from 'next-intl';

export default function ForReviewers() {
  const t = useTranslations('landing.reviewers');
  return (
    <section id="for-reviewers" className="border-b border-border px-4 py-16 sm:px-6 md:py-20">
      <div className="mx-auto flex max-w-6xl flex-col gap-6 md:flex-row md:items-end md:justify-between">
        <div>
          <h2 className="font-serif text-3xl font-semibold text-text">{t('title')}</h2>
          <p className="mt-3 max-w-2xl leading-relaxed text-text-muted">{t('text')}</p>
        </div>
        <Link href="/login" className="btn-secondary shrink-0 self-start px-5 py-2.5 md:self-auto">
          {t('signIn')}
        </Link>
      </div>
    </section>
  );
}
