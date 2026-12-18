import { useTranslations } from 'next-intl';

// Each step's name and description are landing.pipeline.steps.<id>
const steps = ['submit', 'desk', 'review', 'decision'] as const;

export default function Pipeline() {
  const t = useTranslations('landing.pipeline');
  return (
    <section id="how-it-works" className="border-b border-border bg-surface px-4 py-16 sm:px-6 md:py-20">
      <div className="mx-auto max-w-6xl">
        <h2 className="font-serif text-3xl font-semibold text-text">{t('title')}</h2>
        <p className="mt-3 max-w-2xl leading-relaxed text-text-muted">{t('intro')}</p>
        <ol className="stagger-children mt-10 grid gap-8 sm:grid-cols-2 lg:grid-cols-4">
          {steps.map((s, i) => (
            <li key={s} className="border-t border-border pt-4">
              <span className="font-serif text-sm tabular-nums text-text-muted">{i + 1}</span>
              <h3 className="mt-1 font-sans text-base font-medium tracking-normal text-text">{t(`steps.${s}.label`)}</h3>
              <p className="mt-2 leading-relaxed text-text-muted">{t(`steps.${s}.desc`)}</p>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
