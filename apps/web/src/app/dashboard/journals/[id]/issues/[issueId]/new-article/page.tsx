'use client';

/**
 * Enter an article by hand (SPEC-publishing R2 `MANUAL`; task PB6): a
 * back-catalogue article with its PDF, into a draft issue. The PDF is
 * cleaned on upload like any galley.
 */
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useParams, useRouter } from 'next/navigation';
import PageHeader from '@/components/PageHeader';
import ArticleForm from '@/components/publishing/ArticleForm';
import { journalSettingsApi } from '@/lib/api';
import { publishingApi } from '@/lib/publishing-api';

export default function NewArticlePage() {
  const { id, issueId } = useParams<{ id: string; issueId: string }>();
  const router = useRouter();
  const t = useTranslations('publishing');
  const tc = useTranslations('common');
  const [primary, setPrimary] = useState<string | null>(null);
  const [license, setLicense] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [doi, setDoi] = useState('');

  useEffect(() => {
    // The journal's default license, as a URL from the catalog
    Promise.all([journalSettingsApi.get(id), journalSettingsApi.catalog()])
      .then(([settings, catalog]) => {
        setPrimary(settings.data.primary_language ?? 'en');
        const lic = catalog.data.licenses.find((l) => l.id === settings.data.default_license);
        setLicense(lic?.url ?? null);
      })
      .catch(() => setPrimary('en'));
  }, [id]);

  return (
    <div className="page">
      <PageHeader
        className="mb-6"
        eyebrow={<Link href={`/dashboard/journals/${id}/issues/${issueId}`} className="hover:underline">{t('newArticle.back')}</Link>}
        title={t('newArticle.title')}
        description={t('newArticle.description')}
      />
      {!primary && <p aria-busy="true" className="text-text-muted">{tc('loading')}</p>}
      {primary && (
        <ArticleForm
          initial={{
            texts: [],
            contributors: [],
            references: [],
            license_url: license,
            article_type: null,
            first_page: null,
            last_page: null,
            article_number: null,
          }}
          primaryLanguage={primary}
          submitLabel={t('newArticle.submit')}
          busyLabel={t('newArticle.busy')}
          failure={t('newArticle.failed')}
          onSubmit={async (fields) => {
            if (!file) throw new Error(t('newArticle.choosePdf'));
            const { data } = await publishingApi.enterByHand(id, issueId, fields, doi.trim() || null, file);
            router.push(`/dashboard/journals/${id}/articles/${data.id}`);
          }}
        >
          <fieldset className="grid gap-4 md:grid-cols-2">
            <legend className="sr-only">{t('newArticle.pdfAndDoi')}</legend>
            <div>
              <label htmlFor="pdf" className="label-base">{t('newArticle.pdf')}</label>
              <input id="pdf" type="file" accept=".pdf,application/pdf" className="text-sm" required
                onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            </div>
            <div>
              <label htmlFor="doi" className="label-base">{t('newArticle.doi')} <span className="text-text-muted">{t('optional')}</span></label>
              <input id="doi" className="input-base w-full font-mono" placeholder="10.1234/abc.2019.4" value={doi}
                onChange={(e) => setDoi(e.target.value)} />
            </div>
          </fieldset>
        </ArticleForm>
      )}
    </div>
  );
}
