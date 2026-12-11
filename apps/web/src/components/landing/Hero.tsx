import { useTranslations } from 'next-intl';
import { SubmitLink } from './AuthLinks';

// Static illustration of a review report. Not real data.
function ReportExcerpt() {
  const t = useTranslations('landing.hero');
  return (
    <figure className="card p-5 sm:p-6" aria-label={t('example')}>
      <div className="flex items-start justify-between gap-4 border-b border-border pb-4">
        <div className="min-w-0">
          <p className="text-xs text-text-muted">{t('exampleLabel')}</p>
          <p className="mt-1 font-serif text-lg leading-snug text-text">
            {t('exampleTitle')}
          </p>
        </div>
        <span className="badge badge-warning shrink-0">{t('exampleDecision')}</span>
      </div>
      <dl className="mt-4 space-y-4 text-sm">
        <div>
          <dt className="font-medium text-text">{t('methods')}</dt>
          <dd className="mt-1 leading-relaxed text-text-muted">
            {t('methodsText')}
          </dd>
        </div>
        <div>
          <dt className="font-medium text-text">{t('statistics')}</dt>
          <dd className="mt-1 leading-relaxed text-text-muted">
            {t('statisticsText')}
          </dd>
        </div>
        <div>
          <dt className="font-medium text-text">{t('changes')}</dt>
          <dd className="mt-1 text-text-muted">
            <ol className="list-decimal space-y-1 pl-5">
              <li>{t('change1')}</li>
              <li>{t('change2')}</li>
            </ol>
          </dd>
        </div>
      </dl>
    </figure>
  );
}

export default function Hero() {
  const t = useTranslations('landing.hero');

  return (
    <section className="border-b border-border px-4 py-16 sm:px-6 md:py-24">
      <div className="mx-auto grid max-w-6xl items-center gap-12 lg:grid-cols-2">
        <div>
          <h1 className="font-serif text-4xl font-semibold leading-tight text-text sm:text-5xl">
            {t('title')}
          </h1>
          <p className="mt-6 max-w-xl text-lg leading-relaxed text-text-muted">{t('lede')}</p>
          <div className="mt-8 flex flex-col gap-3 sm:flex-row">
            <SubmitLink label={t('submit')} />
            <a href="#how-it-works" className="btn-secondary px-5 py-2.5">{t('how')}</a>
          </div>
          <p className="mt-6 text-sm text-text-muted">{t('license')}</p>
        </div>
        <ReportExcerpt />
      </div>
    </section>
  );
}
