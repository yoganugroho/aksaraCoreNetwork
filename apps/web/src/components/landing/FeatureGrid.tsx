import { useTranslations } from 'next-intl';

// Each feature's title and description are landing.features.items.<id>
const features = ['workflow', 'blind', 'ai', 'keys', 'rules', 'site', 'publish', 'index', 'ojs'] as const;

export default function FeatureGrid() {
  const t = useTranslations('landing.features');
  return (
    <section id="features" className="border-b border-border px-4 py-16 sm:px-6 md:py-20">
      <div className="mx-auto max-w-6xl">
        <h2 className="font-serif text-3xl font-semibold text-text">{t('title')}</h2>
        <dl className="stagger-children mt-10 grid gap-x-12 gap-y-8 sm:grid-cols-2 lg:grid-cols-3">
          {features.map((f) => (
            <div key={f} className="border-t border-border pt-4">
              <dt className="font-medium text-text">{t(`items.${f}.title`)}</dt>
              <dd className="mt-2 leading-relaxed text-text-muted">{t(`items.${f}.desc`)}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}
