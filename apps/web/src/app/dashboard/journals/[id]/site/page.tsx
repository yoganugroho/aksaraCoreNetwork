'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { ArrowLeftIcon } from '@heroicons/react/24/outline';
import PageHeader from '@/components/PageHeader';
import { useAuth } from '@/contexts/AuthContext';
import {
  apiErrorMessage,
  journalSettingsApi,
  journalSiteApi,
  publicJournalsApi,
  type JournalSettings,
  type PublicJournal,
  type SiteView,
} from '@/lib/api';
import { canEditJournal } from '@/lib/journalAccess';
import LookForm, { type Look } from '@/components/journal-site/settings/LookForm';
import ImageUploader from '@/components/journal-site/settings/ImageUploader';
import BoardEditor from '@/components/journal-site/settings/BoardEditor';
import IndexerEditor from '@/components/journal-site/settings/IndexerEditor';
import SitePreview from '@/components/journal-site/settings/SitePreview';
import WebAddress from '@/components/journal-site/settings/WebAddress';

type LoadState = 'loading' | 'ready' | 'forbidden' | 'not-found' | 'error';

export default function JournalSitePage() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const t = useTranslations('siteSettings.page');
  const canEdit = canEditJournal(user, id);

  const [settings, setSettings] = useState<JournalSettings | null>(null);
  const [site, setSite] = useState<SiteView | null>(null);
  const [publicJournal, setPublicJournal] = useState<PublicJournal | null>(null);
  const [look, setLook] = useState<Look | null>(null);
  const [loadState, setLoadState] = useState<LoadState>('loading');
  const [loadError, setLoadError] = useState('');

  const load = useCallback(async () => {
    try {
      const [s, v] = await Promise.all([journalSettingsApi.get(id), journalSiteApi.get(id)]);
      const p = await publicJournalsApi.get(s.data.short_name);
      setSettings(s.data);
      setSite(v.data);
      setPublicJournal(p.data);
      setLook({ site_template: s.data.site_template, site_font: s.data.site_font, site_accent: s.data.site_accent });
      setLoadState('ready');
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 403) setLoadState('forbidden');
      else if (status === 404 || status === 422) setLoadState('not-found');
      else {
        setLoadError(apiErrorMessage(err, t('loadFailed')));
        setLoadState('error');
      }
    }
  }, [id, t]);

  useEffect(() => { load(); }, [load]);

  const backLink = (
    <Link href="/dashboard/journal-specs" className="btn-ghost inline-flex items-center gap-2 px-2 py-2 text-sm">
      <ArrowLeftIcon className="h-4 w-4" aria-hidden /> {t('back')}
    </Link>
  );

  if (loadState === 'loading') {
    return (
      <div className="page space-y-3" aria-busy="true" aria-label={t('loading')}>
        {[1, 2, 3].map((i) => (
          <div key={i} className="card p-5"><div className="skeleton h-16 w-full rounded" /></div>
        ))}
      </div>
    );
  }

  if (loadState !== 'ready' || !settings || !site || !publicJournal || !look) {
    const title = loadState === 'forbidden' ? t('forbiddenTitle') : loadState === 'not-found' ? t('notFoundTitle') : t('errorTitle');
    const message = loadState === 'forbidden' ? t('forbidden') : loadState === 'not-found' ? t('notFound') : loadError;
    return (
      <div className="page">
        {backLink}
        <div className="card mt-4 p-8 text-center">
          <p className="mb-1 font-medium text-text">{title}</p>
          <p role="alert" className="text-sm text-text-subtle">{message}</p>
          {loadState === 'error' && (
            <button type="button" onClick={() => { setLoadState('loading'); load(); }} className="btn-secondary mt-4 text-sm">
              {t('tryAgain')}
            </button>
          )}
        </div>
      </div>
    );
  }

  const preview: PublicJournal = {
    ...publicJournal,
    site: {
      template: look.site_template,
      font: look.site_font,
      accent: look.site_accent,
      logo: site.logo,
      cover: site.cover,
    },
    board: site.board,
    indexers: site.indexers,
  };
  const publicHref = settings.custom_domain ? `https://${settings.custom_domain}/` : `/j/${settings.short_name}`;

  return (
    <div className="page-wide">
      {backLink}
      <PageHeader
        className="mt-4 mb-6"
        eyebrow={settings.name}
        title={t('title')}
        description={
          canEdit ? t('canEdit') : t('readOnly')
        }
        actions={
          <a href={publicHref} target="_blank" rel="noreferrer" className="btn-secondary text-sm">
            {t('viewPublic')}<span aria-hidden> ↗</span>
            <span className="sr-only"> {t('newTabNote')}</span>
          </a>
        }
      />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_28rem]">
        <div className="min-w-0 space-y-6">
          <LookForm
            journalId={id}
            journalName={settings.name}
            saved={settings}
            canEdit={canEdit}
            draft={look}
            onDraft={setLook}
            onSaved={(s) => {
              setSettings(s);
              setLook({ site_template: s.site_template, site_font: s.site_font, site_accent: s.site_accent });
            }}
          />

          <section aria-labelledby="images-title" className="card space-y-6 p-6">
            <h2 id="images-title" className="font-semibold text-text">{t('images')}</h2>
            <ImageUploader
              journalId={id}
              kind="LOGO"
              label={t('logo')}
              help={t('logoHelp')}
              asset={site.logo}
              canEdit={canEdit}
              onChange={(logo) => setSite((s) => (s ? { ...s, logo } : s))}
            />
            <ImageUploader
              journalId={id}
              kind="COVER"
              label={t('cover')}
              help={t('coverHelp')}
              asset={site.cover}
              canEdit={canEdit}
              onChange={(cover) => setSite((s) => (s ? { ...s, cover } : s))}
            />
          </section>

          <BoardEditor journalId={id} board={site.board} canEdit={canEdit} onChange={setSite} />
          <IndexerEditor journalId={id} indexers={site.indexers} canEdit={canEdit} onChange={setSite} />

          <WebAddress journalId={id} saved={settings} canEdit={canEdit} onSaved={setSettings} />
        </div>

        <SitePreview journal={preview} homeHref={publicHref} />
      </div>
    </div>
  );
}
