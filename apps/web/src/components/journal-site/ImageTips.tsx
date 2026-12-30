import { useTranslations } from 'next-intl';

/** What makes a good logo or cover, under its upload field. The limits follow SiteHeader, HeroCover and PublisherPortal. */
export default function ImageTips({ kind }: { kind: 'LOGO' | 'COVER' }) {
  const t = useTranslations('imageTips');
  const tips =
    kind === 'COVER'
      ? [t('cover.centre'), t('cover.corner'), t('cover.noText'), t('cover.bright')]
      : [t('logo.crop'), t('logo.wide'), t('logo.simple'), t('logo.dark')];
  return (
    <div className="mt-3 max-w-prose text-xs text-text-muted">
      <p className="font-medium text-text">{t('title')}</p>
      <ul className="mt-1 list-disc space-y-1 pl-4">
        {tips.map((tip) => (
          <li key={tip}>{tip}</li>
        ))}
      </ul>
    </div>
  );
}
