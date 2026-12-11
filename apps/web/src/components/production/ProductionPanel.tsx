'use client';

/**
 * Copyedit, galley and proof for one accepted manuscript (SPEC-production
 * R1–R5; task T6). Staff run it; the submitter or corresponding author
 * answers. Which forms appear comes from the API's `actions` for the caller.
 */
import { useCallback, useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import ActionForm from '@/components/production/ActionForm';
import { apiErrorMessage } from '@/lib/api';
import {
  type Audience,
  type ProductionView,
  can,
  signOffNeedsReason,
  turnKey,
  unfinishedProof,
  waitingDays,
} from '@/lib/production';
import { productionApi } from '@/lib/production-api';
import { filesApi } from '@/lib/submissions-api';
import { useDates } from '@/i18n/hooks';

const DOC = '.pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document';
const PDF = '.pdf,application/pdf';

interface Props {
  manuscriptId: string;
  audience: Audience;
  /** Told when the editorial state may have changed. */
  onChange?: () => void;
}

export default function ProductionPanel({ manuscriptId, audience, onChange }: Props) {
  const { day } = useDates();
  const t = useTranslations('production');
  const [view, setView] = useState<ProductionView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);

  const load = useCallback(() => {
    productionApi.view(manuscriptId)
      .then((r) => setView(r.data))
      .catch((err) => setError(apiErrorMessage(err, t('loadFailed'))));
  }, [manuscriptId, t]);

  useEffect(load, [load]);

  const done = () => {
    load();
    onChange?.();
  };

  const download = async (fileId: string) => {
    try {
      const { data } = await filesApi.downloadLink(fileId);
      window.open(filesApi.absolute(data.url), '_blank', 'noopener');
    } catch (err) {
      setError(apiErrorMessage(err, t('fileFailed')));
    }
  };

  const fileLink = (fileId: string | null, label: string) =>
    fileId && <button type="button" className="link" onClick={() => download(fileId)}>{label}</button>;

  if (error) return <p role="alert" className="notice notice-danger">{error}</p>;
  if (!view) return <p aria-busy="true" className="text-text-muted">{t('loading')}</p>;

  const turn = turnKey(view, audience);
  const line = turn ? t(`turn.${turn}`) : null;
  const days = waitingDays(view.since);
  const openRound = view.rounds.find((r) => r.status === 'OPEN') ?? null;
  const proof = unfinishedProof(view);

  return (
    <section aria-labelledby="production-heading" className="space-y-6">
      <div className="space-y-1">
        <h2 id="production-heading" className="font-display text-lg">{t('title')}</h2>
        {line && (
          <p className="text-sm">
            {line}
            {days !== null && <span className="text-text-muted">{t('since', { days })}</span>}
          </p>
        )}
      </div>
      {warning && <p role="status" className="notice notice-warning">{warning}</p>}

      {view.skip && (
        <p className="text-sm text-text-muted">
          {t('skipped', { date: day(view.skip.skipped_at) })}{view.skip.note && t('skippedNote', { note: view.skip.note })}
        </p>
      )}

      {view.rounds.length > 0 && (
        <div className="space-y-2">
          <h3 className="font-medium">{t('copyedit')}</h3>
          <ol className="space-y-3">
            {view.rounds.map((r) => (
              <li key={r.id} className="card space-y-1 p-4 text-sm">
                <p>
                  <span className="font-medium">{t('round', { number: r.number })}</span>
                  <span className="text-text-muted">{t('roundSent', { date: day(r.sent_at), status: t.has(`roundStatus.${r.status}`) ? t(`roundStatus.${r.status}`) : r.status })}</span>
                </p>
                <p className="whitespace-pre-line">{r.editor_note}</p>
                <p>{fileLink(r.editor_file_id, t('copyeditedFile'))}</p>
                {r.answered_at && (
                  <div className="border-l-2 border-border pl-3">
                    <p className="text-text-muted">{t('answered', { date: day(r.answered_at) })}</p>
                    {r.answer_note && <p className="whitespace-pre-line">{r.answer_note}</p>}
                    {fileLink(r.author_file_id, t('authorsFile'))}
                  </div>
                )}
              </li>
            ))}
          </ol>
        </div>
      )}

      {view.galleys.length > 0 && (
        <div className="space-y-2">
          <h3 className="font-medium">{t('galleys')}</h3>
          <ul className="space-y-1 text-sm">
            {[...view.galleys].reverse().map((g) => (
              <li key={g.file_id}>
                {fileLink(g.file_id, g.original_filename)}
                <span className="text-text-muted">
                  {' '}· {day(g.uploaded_at)}
                  {g.current ? t('current') : t('superseded')}
                  {g.signed_off && t('signedOff')}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {view.proofs.length > 0 && (
        <div className="space-y-2">
          <h3 className="font-medium">{t('proofs')}</h3>
          <ol className="space-y-3">
            {view.proofs.map((p) => (
              <li key={p.id} className="card space-y-1 p-4 text-sm">
                <p>
                  <span className="font-medium">{t('requested', { date: day(p.requested_at) })}</span>
                  <span className="text-text-muted"> · {t.has(`proofStatus.${p.status}`) ? t(`proofStatus.${p.status}`) : p.status}</span>
                </p>
                {p.author_note && <p className="whitespace-pre-line">{p.author_note}</p>}
                {fileLink(p.author_file_id, t('corrections'))}
                {p.override_reason && (
                  <p className="text-text-muted">{t('overridden', { reason: p.override_reason })}</p>
                )}
              </li>
            ))}
          </ol>
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        {can(view, 'send_copyedit') && (
          <ActionForm
            title={view.rounds.length ? t('actions.sendCopyedit.titleRound', { number: view.rounds.length + 1 }) : t('actions.sendCopyedit.title')}
            description={t('actions.sendCopyedit.description')}
            note={{ label: t('noteToAuthor'), required: true }}
            file={{ label: t('actions.sendCopyedit.file'), required: true, accept: DOC }}
            submitLabel={t('actions.sendCopyedit.submit')} busyLabel={t('sending')} failure={t('actions.sendCopyedit.failed')}
            onSubmit={(note, file) => productionApi.sendCopyedit(manuscriptId, note, file as File)}
            onDone={done}
          />
        )}
        {can(view, 'skip_copyedit') && (
          <ActionForm
            title={t('actions.skip.title')}
            description={t('actions.skip.description')}
            note={{ label: t('actions.skip.note'), required: true }}
            submitLabel={t('actions.skip.submit')} busyLabel={t('actions.skip.busy')} failure={t('actions.skip.failed')} secondary
            onSubmit={(note) => productionApi.skipCopyedit(manuscriptId, note)}
            onDone={done}
          />
        )}
        {can(view, 'approve_copyedit') && openRound && (
          <ActionForm
            title={t('actions.approveCopyedit.title')}
            note={{ label: t('noteToEditor'), required: false }}
            submitLabel={t('actions.approveCopyedit.submit')} busyLabel={t('approving')} failure={t('yourApprovalFailed')}
            onSubmit={(note) => productionApi.approveCopyedit(manuscriptId, openRound.number, note)}
            onDone={done}
          />
        )}
        {can(view, 'request_changes') && openRound && (
          <ActionForm
            title={t('actions.requestChanges.title')}
            note={{ label: t('actions.requestChanges.note'), required: true }}
            file={{ label: t('actions.requestChanges.file'), required: false, accept: DOC }}
            submitLabel={t('actions.requestChanges.submit')} busyLabel={t('sending')} failure={t('actions.requestChanges.failed')} secondary
            onSubmit={(note, file) => productionApi.requestChanges(manuscriptId, openRound.number, note, file)}
            onDone={done}
          />
        )}
        {can(view, 'upload_galley') && (
          <ActionForm
            title={view.galleys.length ? t('actions.galley.titleNew') : t('actions.galley.title')}
            description={t('actions.galley.description')}
            file={{ label: t('actions.galley.file'), required: true, accept: PDF }}
            submitLabel={t('actions.galley.submit')} busyLabel={t('actions.galley.busy')} failure={t('actions.galley.failed')}
            onSubmit={async (_note, file) => {
              const { data } = await productionApi.uploadGalley(manuscriptId, file as File);
              setWarning(
                data.warnings.includes('no-text-layer')
                  ? t('noTextLayer')
                  : null,
              );
            }}
            onDone={done}
          />
        )}
        {can(view, 'request_proof') && (
          <ActionForm
            title={t('actions.requestProof.title')}
            description={t('actions.requestProof.description')}
            submitLabel={t('actions.requestProof.submit')} busyLabel={t('actions.requestProof.busy')} failure={t('actions.requestProof.failed')}
            onSubmit={() => productionApi.requestProof(manuscriptId)}
            onDone={done}
          />
        )}
        {can(view, 'approve_proof') && proof && (
          <ActionForm
            title={t('actions.approveProof.title')}
            description={t('actions.approveProof.description')}
            note={{ label: t('noteToEditor'), required: false }}
            submitLabel={t('actions.approveProof.submit')} busyLabel={t('approving')} failure={t('yourApprovalFailed')}
            onSubmit={(note) => productionApi.approveProof(manuscriptId, proof.id, note)}
            onDone={done}
          />
        )}
        {can(view, 'send_corrections') && proof && (
          <ActionForm
            title={t('actions.corrections.title')}
            note={{ label: t('actions.corrections.note'), required: true }}
            file={{ label: t('actions.corrections.file'), required: false, accept: DOC }}
            submitLabel={t('actions.corrections.submit')} busyLabel={t('sending')} failure={t('actions.corrections.failed')} secondary
            onSubmit={(note, file) => productionApi.sendCorrections(manuscriptId, proof.id, note, file)}
            onDone={done}
          />
        )}
        {can(view, 'sign_off') && proof && (
          <ActionForm
            title={signOffNeedsReason(view) ? t('actions.signOff.titleOverride') : t('actions.signOff.title')}
            description={
              signOffNeedsReason(view)
                ? t('actions.signOff.descriptionOverride')
                : t('actions.signOff.description')
            }
            note={signOffNeedsReason(view) ? { label: t('actions.signOff.reason'), required: true } : undefined}
            submitLabel={t('actions.signOff.submit')} busyLabel={t('actions.signOff.busy')} failure={t('actions.signOff.failed')}
            onSubmit={(reason) => productionApi.signOff(manuscriptId, proof.id, reason || undefined)}
            onDone={done}
          />
        )}
      </div>
    </section>
  );
}
