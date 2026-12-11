import { useLocale, useTranslations } from 'next-intl';
import type { PublicJournal } from '@/lib/api';
import { aiPolicySummary } from '@/lib/journal-settings';
import { issns, languages } from './format';

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="py-3 first:pt-0">
      <dt className="text-xs font-semibold uppercase tracking-wide text-text-subtle">{label}</dt>
      <dd className="mt-1 text-sm text-text">{children}</dd>
    </div>
  );
}

/** The policy in the page's language (the API's `summary` is English only). */
function policyLines(p: PublicJournal['ai_policy'], t: (key: string, values?: Record<string, string>) => string) {
  const policy = {
    ai_enabled: p.ai_enabled,
    allowed_assistants: p.assistants.map((a) => a.id),
    allowed_providers: p.providers,
    ai_local_only: p.local_only,
    author_disclosure_required: p.author_disclosure_required,
    author_consent_required: p.author_consent_required,
  };
  return aiPolicySummary(policy, Object.fromEntries(p.assistants.map((a) => [a.id, a.name])), t);
}

/** Key facts, peer review and AI policy for the aside. */
export default function JournalFacts({ journal }: { journal: PublicJournal }) {
  const t = useTranslations('site');
  const tp = useTranslations('journalSettings.policy');
  const langs = languages(journal, useLocale());
  // The label says ISSN: the value is just the list
  const issn = issns(journal).map((x) => t('issnKind', x)).join(' · ');
  return (
    <div className="space-y-6">
      <section aria-labelledby="facts" className="card p-5">
        <h2 id="facts" className="sr-only">{t('facts.title')}</h2>
        <dl className="divide-y divide-border-subtle">
          <Fact label={t('facts.review')}>
            {t(`review.${journal.blind_mode}.label`)}
            <span className="mt-1 block text-xs text-text-muted">{t(`review.${journal.blind_mode}.detail`)}</span>
          </Fact>
          <Fact label={t('facts.reviewTime')}>{t('facts.reviewDays', { days: journal.review_days })}</Fact>
          {issn && <Fact label={t('facts.issn')}><span className="tabular-nums">{issn}</span></Fact>}
          {langs.length > 0 && <Fact label={t('facts.languages', { count: langs.length })}>{langs.join(', ')}</Fact>}
          <Fact label={t('facts.license')}>
            {journal.license ? (
              <a href={journal.license.url} target="_blank" rel="noreferrer" className="link">
                {journal.license.name}
              </a>
            ) : (
              t('facts.notSet')
            )}
          </Fact>
          {journal.contact_email && (
            <Fact label={t('facts.contact')}>
              <a href={`mailto:${journal.contact_email}`} className="link break-all">{journal.contact_email}</a>
            </Fact>
          )}
        </dl>
      </section>

      <section aria-labelledby="ai-policy" className="card p-5">
        <h2 id="ai-policy" className="font-serif text-lg font-semibold text-text">{t('facts.aiPolicy')}</h2>
        <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-text">
          {policyLines(journal.ai_policy, tp).map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </section>
    </div>
  );
}
