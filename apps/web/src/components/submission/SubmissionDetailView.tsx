'use client';

/**
 * A submitted manuscript as its viewer may see it (SPEC-submissions R9).
 * The API decides what's in the response (author or staff schema); this
 * shows the staff-only parts only when they are there.
 */
import { useLocale, useTranslations } from 'next-intl';
import { useDates, useStateLabel } from '@/i18n/hooks';
import { languageName } from '@/components/journal-site/format';
import { CREDIT_ROLES, stateTone, type SubmissionDetail } from '@/lib/submissions';
import { filesApi } from '@/lib/submissions-api';

const ROLE_IDS = new Set(CREDIT_ROLES.map((r) => r.id));

export default function SubmissionDetailView({ detail }: { detail: SubmissionDetail }) {
  const t = useTranslations('submissions');
  const locale = useLocale();
  const stateLabel = useStateLabel();
  const { day: date } = useDates();
  const v = detail.submitted;
  const download = async (fileId: string) => {
    const { data } = await filesApi.downloadLink(fileId);
    window.location.assign(filesApi.absolute(data.url));
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className={`badge badge-${stateTone(detail.editorial_state)}`}>{stateLabel(detail.editorial_state)}</span>
        {detail.display_number && <span className="font-mono">{detail.display_number}</span>}
        <span className="text-text-muted">{detail.journal_name}</span>
        <span className="text-text-muted">{t('detail.version', { number: detail.version_number })}</span>
      </div>

      {detail.withdrawn_at && (
        <p className="notice notice-info text-sm">
          {detail.withdrawal_reason
            ? t('detail.withdrawnReason', { date: date(detail.withdrawn_at), reason: detail.withdrawal_reason })
            : t('detail.withdrawn', { date: date(detail.withdrawn_at) })}
        </p>
      )}

      {!v && <p className="text-text-muted">{t('detail.notSubmitted')}</p>}
      {v && (
        <>
          {v.texts.map((text) => (
            <section key={text.language} className="space-y-2">
              {v.texts.length > 1 && <p className="text-xs uppercase text-text-muted">{languageName(text.language, locale)}</p>}
              <h2 className="text-xl font-semibold">{text.title}</h2>
              <p className="whitespace-pre-line text-sm">{text.abstract}</p>
              {text.keywords && text.keywords.length > 0 && (
                <p className="text-sm text-text-muted">{t('detail.keywords', { keywords: text.keywords.join(', ') })}</p>
              )}
            </section>
          ))}

          <section>
            <h3 className="font-medium mb-2">{t('detail.authors')}</h3>
            <ol className="space-y-2 text-sm">
              {v.contributors.map((c) => (
                <li key={c.position}>
                  <span className="font-medium">{c.display_name}</span>
                  {c.is_corresponding && <span className="badge badge-neutral ml-2">{t('detail.corresponding')}</span>}
                  {c.orcid_id && (
                    <span className="ml-2 font-mono text-xs">
                      {c.orcid_id}{c.orcid_verified ? t('detail.verified') : ''}
                    </span>
                  )}
                  {c.email && <span className="ml-2 text-text-muted">{c.email}</span>}
                  {c.affiliations.length > 0 && (
                    <span className="block text-text-muted">{c.affiliations.map((a) => a.name).join('; ')}</span>
                  )}
                  {c.credit_roles.length > 0 && (
                    <span className="block text-xs text-text-muted">{c.credit_roles.map((r) => (ROLE_IDS.has(r) ? t(`credit.${r}`) : r)).join(', ')}</span>
                  )}
                </li>
              ))}
            </ol>
            {detail.contributor_changes && (
              <p className="notice notice-warning text-sm mt-3">
                {t('detail.changed')}
                {detail.contributor_changes.added.length > 0 && t('detail.added', { names: detail.contributor_changes.added.join(', ') })}
                {detail.contributor_changes.removed.length > 0 && t('detail.removed', { names: detail.contributor_changes.removed.join(', ') })}
                {detail.contributor_changes.order_changed && t('detail.reordered')}.
              </p>
            )}
          </section>

          <section>
            <h3 className="font-medium mb-2">{t('detail.declarations')}</h3>
            <dl className="grid gap-1 text-sm sm:grid-cols-[12rem_1fr]">
              <dt className="text-text-muted">{t('detail.aiUse')}</dt>
              <dd>{v.declarations.ai_use ? (v.declarations.ai_use.used ? v.declarations.ai_use.description : t('detail.none')) : '—'}</dd>
              <dt className="text-text-muted">{t('detail.conflicts')}</dt>
              <dd>{v.declarations.conflicts ? (v.declarations.conflicts.none ? t('detail.none') : v.declarations.conflicts.text) : '—'}</dd>
              {v.declarations.funding && (
                <>
                  <dt className="text-text-muted">{t('detail.funding')}</dt>
                  <dd>{v.declarations.funding.map((f) => [f.funder, f.grant].filter(Boolean).join(' ')).join('; ')}</dd>
                </>
              )}
              {v.declarations.ethics && (
                <>
                  <dt className="text-text-muted">{t('detail.ethics')}</dt>
                  <dd>{v.declarations.ethics}</dd>
                </>
              )}
              <dt className="text-text-muted">{t('detail.license')}</dt>
              <dd>{v.license.url ? <a href={v.license.url} className="underline">{v.license.id}</a> : '—'}</dd>
            </dl>
          </section>

          {v.cover_letter && (
            <section>
              <h3 className="font-medium mb-2">{t('detail.coverLetter')}</h3>
              <p className="whitespace-pre-line text-sm">{v.cover_letter}</p>
            </section>
          )}
          {v.response_to_reviewers && (
            <section>
              <h3 className="font-medium mb-2">{t('detail.response')}</h3>
              <p className="whitespace-pre-line text-sm">{v.response_to_reviewers}</p>
            </section>
          )}
          {v.references.length > 0 && (
            <section>
              <h3 className="font-medium mb-2">{t('detail.references')}</h3>
              <ol className="list-decimal pl-5 text-xs space-y-1">
                {v.references.map((r, i) => <li key={i}>{r}</li>)}
              </ol>
            </section>
          )}
        </>
      )}

      {detail.reviewer_suggestions && detail.reviewer_suggestions.length > 0 && (
        <section>
          <h3 className="font-medium mb-2">{t('detail.suggestions')}</h3>
          <ul className="text-sm space-y-1">
            {detail.reviewer_suggestions.map((s, i) => (
              <li key={i}>
                <span className={`badge ${s.kind === 'EXCLUDED' ? 'badge-warning' : 'badge-neutral'} mr-2`}>
                  {s.kind === 'EXCLUDED' ? t('detail.dontInvite') : t('detail.suggested')}
                </span>
                {s.name}{s.email && ` <${s.email}>`}{s.reason && <span className="text-text-muted"> — {s.reason}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h3 className="font-medium mb-2">{t('detail.files')}</h3>
        <ul className="text-sm space-y-1">
          {detail.files.map((f) => (
            <li key={f.id} className="flex items-center justify-between gap-3">
              <span>
                {f.original_filename}
                <span className="text-text-muted">{t('detail.fileVersion', { number: f.version_number })}{f.component ? ` · ${t(`components.${f.component}`)}` : ''}</span>
              </span>
              <button type="button" className="btn-ghost text-sm" onClick={() => download(f.id)}>
                {t.rich('detail.download', { name: f.original_filename, hidden: (chunks) => <span className="sr-only">{chunks}</span> })}
              </button>
            </li>
          ))}
        </ul>
      </section>

      <p className="text-xs text-text-muted">
        {t('detail.versions', { list: detail.versions.map((x) => t('detail.versionDate', { number: x.number, date: date(x.submitted_at) })).join(', ') })}
      </p>
    </div>
  );
}
