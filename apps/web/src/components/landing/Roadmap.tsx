import { useTranslations } from 'next-intl';

// Each item's title and description are landing.roadmap.items.<id>
const planned = ['integrity', 'finder', 'agents', 'pool'] as const;

export default function Roadmap() {
  const t = useTranslations('landing.roadmap');
  return (
    <section id="roadmap" className="border-b border-border bg-surface px-4 py-16 sm:px-6 md:py-20">
      <div className="mx-auto max-w-6xl">
        <h2 className="font-serif text-3xl font-semibold text-text">{t('title')}</h2>
        <p className="mt-3 max-w-2xl leading-relaxed text-text-muted">{t('intro')}</p>
        <dl className="mt-10 grid gap-x-12 gap-y-8 sm:grid-cols-2 lg:grid-cols-4">
          {planned.map((p) => (
            <div key={p} className="border-t border-border pt-4">
              <dt className="flex flex-wrap items-center gap-2 font-medium text-text">
                {t(`items.${p}.title`)}
                <span className="badge badge-neutral">{t('planned')}</span>
              </dt>
              <dd className="mt-2 leading-relaxed text-text-muted">{t(`items.${p}.desc`)}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}
