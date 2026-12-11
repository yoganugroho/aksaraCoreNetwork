'use client';

/**
 * Production of an accepted manuscript, for staff (SPEC-production; task
 * T6): copyedit rounds, the galley and its proof. The handling editor and
 * the editor-in-chief act; other staff read.
 */
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { useParams } from 'next/navigation';
import PageHeader from '@/components/PageHeader';
import ProductionPanel from '@/components/production/ProductionPanel';
import Timeline from '@/components/workflow/Timeline';
import type { DeskContext } from '@/lib/workflow';
import { useStaffStateLabel } from '@/i18n/hooks';
import { workflowApi } from '@/lib/workflow-api';

export default function ProductionPage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations('production.page');
  const te = useTranslations('editorial');
  const staffStateLabel = useStaffStateLabel();
  const [desk, setDesk] = useState<DeskContext | null>(null);
  const [version, setVersion] = useState(0);

  const loadHeader = useCallback(() => {
    workflowApi.desk(id).then((r) => setDesk(r.data)).catch(() => setDesk(null));
  }, [id]);

  useEffect(loadHeader, [loadHeader]);

  const s = desk?.submission;

  return (
    <div className="page">
      <PageHeader
        className="mb-6"
        eyebrow={s && (
          <Link href={`/dashboard/journals/${s.journal_id}/production`} className="hover:underline">
            {t('crumb', { journal: s.journal_name })}
          </Link>
        )}
        title={s ? t('titleOf', { number: s.display_number ?? te('submission.title') }) : t('title')}
        description={s && [s.submitted?.texts[0]?.title, staffStateLabel(s.editorial_state)].filter(Boolean).join(' · ')}
      />
      <div className="space-y-10">
        <ProductionPanel
          manuscriptId={id}
          audience="staff"
          onChange={() => {
            loadHeader();
            setVersion((v) => v + 1);
          }}
        />
        <Timeline key={version} manuscriptId={id} />
      </div>
    </div>
  );
}
