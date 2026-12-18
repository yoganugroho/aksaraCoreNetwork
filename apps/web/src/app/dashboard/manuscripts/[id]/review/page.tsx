'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useTranslations } from 'next-intl';
import {
  API_URL,
  manuscriptsApi,
  reviewActionsApi,
  ManuscriptDetail,
  ReviewCommentRead,
  CommentStatus,
  ExportFormat,
} from '@/lib/api';
import {
  ArrowLeftIcon,
  CheckIcon,
  XMarkIcon,
  PencilSquareIcon,
  DocumentArrowDownIcon,
  AcademicCapIcon,
  ChatBubbleLeftEllipsisIcon,
  ChevronDownIcon,
  ChevronUpIcon,
  ArrowPathIcon,
  InformationCircleIcon,
  ShieldCheckIcon,
  BeakerIcon,
  DocumentMagnifyingGlassIcon,
} from '@heroicons/react/24/outline';
import { CheckCircleIcon as CheckCircleSolid } from '@heroicons/react/24/solid';

// ── Helpers ───────────────────────────────────────────────────────────────

// Agent names are manuscripts.workspace.agents.<key>
const agentMeta: Record<string, { color: string; Icon: React.ElementType }> = {
  scope_review:       { color: 'text-text-muted', Icon: DocumentMagnifyingGlassIcon },
  methodology_review: { color: 'text-text-muted', Icon: BeakerIcon },
  writing_review:     { color: 'text-text-muted', Icon: PencilSquareIcon },
  compliance_review:  { color: 'text-text-muted', Icon: ShieldCheckIcon },
  domain_expert:      { color: 'text-text-muted', Icon: AcademicCapIcon },
  meta_review:        { color: 'text-text-muted', Icon: ChatBubbleLeftEllipsisIcon },
};

const severityColor: Record<string, string> = {
  major:         'text-danger',
  minor:         'text-warning',
  informational: 'text-info',
};

// Status names are manuscripts.workspace.status.<status>
const statusStyle: Record<CommentStatus, { card: string; badge: string }> = {
  pending:  { card: 'bg-surface border-border',       badge: 'badge-neutral' },
  accepted: { card: 'bg-success/5 border-success/30', badge: 'badge-success' },
  rejected: { card: 'bg-danger/5 border-danger/30',   badge: 'badge-danger' },
  edited:   { card: 'bg-info/5 border-info/30',       badge: 'badge-info' },
};

// Menu order is the order of the keys; names are manuscripts.workspace.formats.<format>
const EXPORT_FORMATS: Record<ExportFormat, { mime: string; ext: string }> = {
  docx:     { mime: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', ext: 'docx' },
  pdf:      { mime: 'application/pdf', ext: 'pdf' },
  markdown: { mime: 'text/markdown',   ext: 'md' },
  json:     { mime: 'application/json', ext: 'json' },
};

// ── SSE Agent Progress ────────────────────────────────────────────────────

interface AgentEvent {
  agent: string;
  status: 'started' | 'completed' | 'failed';
  message?: string;
}

function AgentProgressPanel({ jobId, onDone }: {
  jobId?: string;
  onDone: () => void;
}) {
  const t = useTranslations('manuscripts.workspace');
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [done, setDone] = useState(false);
  const esRef = useRef<EventSource | null>(null);

  useEffect(() => {
    if (!jobId) return;
    const url = `${API_URL}/jobs/${jobId}/stream`;
    const es = new EventSource(url, { withCredentials: true });
    esRef.current = es;

    es.onmessage = (evt) => {
      try {
        const data = JSON.parse(evt.data) as AgentEvent & { type?: string };
        if (data.type === 'done' || data.agent === 'done') {
          setDone(true);
          es.close();
          onDone();
          return;
        }
        if (data.agent) {
          setEvents((prev) => {
            const idx = prev.findIndex((e) => e.agent === data.agent);
            if (idx >= 0) {
              const updated = [...prev];
              updated[idx] = data;
              return updated;
            }
            return [...prev, data];
          });
        }
      } catch { /* ignore */ }
    };

    es.onerror = () => {
      setDone(true);
      es.close();
      onDone();
    };

    return () => { es.close(); };
  }, [jobId, onDone]);

  if (!jobId) return null;

  return (
    <div className="mb-4 rounded-md p-4 border animate-fade-in bg-surface-sunken border-border">
      <div className="flex items-center gap-2 mb-3">
        <span className="text-sm font-semibold text-text">{t('inProgress')}</span>
        {!done && (
          <ArrowPathIcon className="w-3.5 h-3.5 ml-auto animate-spin text-text-muted" />
        )}
        {done && (
          <CheckCircleSolid className="w-4 h-4 ml-auto text-success" />
        )}
      </div>
      <div className="space-y-2">
        {Object.entries(agentMeta).map(([key, meta]) => {
          const evt = events.find((e) => e.agent === key);
          return (
            <div key={key} className="flex items-center gap-2.5 text-xs">
              <div className="w-4 h-4 flex items-center justify-center flex-shrink-0">
                {evt?.status === 'completed' && <CheckCircleSolid className="w-4 h-4 text-success" />}
                {evt?.status === 'started' && <ArrowPathIcon className="w-3.5 h-3.5 animate-spin text-text-muted" />}
                {evt?.status === 'failed' && <XMarkIcon className="w-4 h-4 text-danger" />}
                {!evt && <div className="w-2 h-2 rounded-full bg-border" />}
              </div>
              <meta.Icon className={`w-3.5 h-3.5 flex-shrink-0 ${evt ? meta.color : 'text-text-subtle'}`} />
              <span className={evt ? 'text-text' : 'text-text-subtle'}>{t(`agents.${key}`)}</span>
              {evt?.message && (
                <span className="ml-auto truncate max-w-[120px] text-text-muted">
                  {evt.message}
                </span>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ── Comment Card ──────────────────────────────────────────────────────────

interface CommentCardProps {
  comment: ReviewCommentRead;
  isHighlighted: boolean;
  onHighlight: (quote?: string) => void;
  onStatusChange: (status: CommentStatus) => Promise<void>;
  onContentEdit: (content: string) => Promise<void>;
  onNoteChange: (note: string) => Promise<void>;
}

function CommentCard({
  comment,
  isHighlighted,
  onHighlight,
  onStatusChange,
  onContentEdit,
  onNoteChange,
}: CommentCardProps) {
  const t = useTranslations('manuscripts.workspace');
  const [isExpanded, setIsExpanded] = useState(true);
  const [isEditing, setIsEditing] = useState(false);
  const [editContent, setEditContent] = useState(comment.content);
  const [noteValue, setNoteValue] = useState(comment.reviewer_note || '');
  const [noteDebounce, setNoteDebounce] = useState<ReturnType<typeof setTimeout> | null>(null);
  const [isSaving, setIsSaving] = useState(false);

  const meta = agentMeta[comment.agent_name || ''] || {
    color: 'text-text-muted',
    Icon: ChatBubbleLeftEllipsisIcon,
  };
  const agentLabel = agentMeta[comment.agent_name || '']
    ? t(`agents.${comment.agent_name}`)
    : comment.agent_name || t('agent');
  const severity = comment.severity || comment.comment_type;
  const style = statusStyle[comment.status];
  const sColor = severityColor[comment.severity || comment.comment_type] || 'text-text-muted';

  const handleAction = async (s: CommentStatus) => {
    setIsSaving(true);
    await onStatusChange(s);
    setIsSaving(false);
  };

  const handleSaveEdit = async () => {
    setIsSaving(true);
    await onContentEdit(editContent);
    setIsEditing(false);
    setIsSaving(false);
  };

  const handleNoteChange = (val: string) => {
    setNoteValue(val);
    if (noteDebounce) clearTimeout(noteDebounce);
    setNoteDebounce(setTimeout(() => onNoteChange(val), 800));
  };

  return (
    <div
      className={`rounded-md border transition-colors overflow-hidden ${style.card} ${isHighlighted ? 'ring-2 ring-ring' : ''}`}
    >
      {/* Header */}
      <div
        className="flex items-center gap-2 px-3 py-2.5 cursor-pointer hover:bg-surface-hover transition-colors"
        onClick={() => setIsExpanded((o) => !o)}
      >
        <div className="w-5 h-5 flex-shrink-0">
          <meta.Icon className={`w-4 h-4 ${meta.color}`} />
        </div>
        <span className="text-xs font-semibold flex-shrink-0 text-text">
          {agentLabel}
        </span>
        {comment.section && (
          <span className="text-xs px-1.5 py-0.5 rounded flex-shrink-0 bg-surface-sunken text-text-muted">
            §{comment.section}
          </span>
        )}
        <div className={`w-1.5 h-1.5 rounded-full flex-shrink-0 bg-current ${sColor}`} />
        <span className={`text-xs flex-shrink-0 ${sColor}`}>
          {t.has(`severity.${severity}`) ? t(`severity.${severity}`) : severity.replace('_', ' ')}
        </span>
        <div className="flex-1" />
        <span className={`badge ${style.badge}`}>
          {t(`status.${comment.status}`)}
        </span>
        {isExpanded
          ? <ChevronUpIcon className="w-3.5 h-3.5 flex-shrink-0 text-text-muted" />
          : <ChevronDownIcon className="w-3.5 h-3.5 flex-shrink-0 text-text-muted" />}
      </div>

      {isExpanded && (
        <div className="px-3 pb-3 space-y-2.5 border-t border-border">
          {/* Comment content */}
          <div className="pt-2.5">
            {isEditing ? (
              <textarea
                value={editContent}
                onChange={(e) => setEditContent(e.target.value)}
                className="w-full text-sm rounded-md p-2 resize-none min-h-[80px] focus:outline-none focus:ring-1 bg-surface-sunken text-text border border-border"
                rows={4}
              />
            ) : (
              <p className="text-sm leading-relaxed text-text">
                {comment.content}
              </p>
            )}
          </div>

          {/* Evidence quote */}
          {comment.evidence_quote && (
            <button
              onClick={() => onHighlight(comment.evidence_quote)}
              className="w-full text-left text-xs italic px-3 py-2 rounded-md border transition-colors hover:border-brand/50 group bg-brand/10 border-brand/30 text-text-muted"
            >
              <span className="font-semibold not-italic text-xs mr-1 text-brand">
                {t('evidence')}
              </span>
              {t('quoted', { quote: comment.evidence_quote })}
            </button>
          )}

          {/* Reviewer note */}
          {(comment.status === 'accepted' || comment.status === 'edited') && (
            <div>
              <label className="text-xs font-medium mb-1 block text-text-muted">
                {t('noteLabel')}
              </label>
              <textarea
                value={noteValue}
                onChange={(e) => handleNoteChange(e.target.value)}
                placeholder={t('notePlaceholder')}
                rows={2}
                className="w-full text-xs rounded-md p-2 resize-none focus:outline-none bg-surface-sunken text-text border border-border"
              />
            </div>
          )}

          {/* Action buttons */}
          <div className="flex gap-2 flex-wrap pt-0.5">
            {isEditing ? (
              <>
                <button
                  onClick={handleSaveEdit}
                  disabled={isSaving}
                  className="flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-md font-medium transition-colors bg-info/10 text-info border border-info/30"
                >
                  <CheckIcon className="w-3.5 h-3.5" /> {t('saveEdit')}
                </button>
                <button
                  onClick={() => { setIsEditing(false); setEditContent(comment.content); }}
                  className="flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-md font-medium transition-colors bg-surface-sunken text-text-muted border border-border"
                >
                  <XMarkIcon className="w-3.5 h-3.5" /> {t('cancel')}
                </button>
              </>
            ) : (
              <>
                <button
                  onClick={() => handleAction('accepted')}
                  disabled={isSaving || comment.status === 'accepted'}
                  className={`flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-md font-medium border border-success/30 text-success transition-colors cursor-pointer disabled:cursor-default ${comment.status === 'accepted' ? 'bg-success/20' : 'bg-success/5 hover:bg-success/10'}`}
                >
                  <CheckIcon className="w-3.5 h-3.5" /> {t('keep')}
                </button>
                <button
                  onClick={() => { setIsEditing(true); setEditContent(comment.content); }}
                  disabled={isSaving}
                  className={`flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-md font-medium border border-info/30 text-info transition-colors cursor-pointer disabled:cursor-default ${comment.status === 'edited' ? 'bg-info/20' : 'bg-info/5 hover:bg-info/10'}`}
                >
                  <PencilSquareIcon className="w-3.5 h-3.5" /> {t('edit')}
                </button>
                <button
                  onClick={() => handleAction('rejected')}
                  disabled={isSaving || comment.status === 'rejected'}
                  className={`flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-md font-medium border border-danger/30 text-danger transition-colors cursor-pointer disabled:cursor-default ${comment.status === 'rejected' ? 'bg-danger/20' : 'bg-danger/5 hover:bg-danger/10'}`}
                >
                  <XMarkIcon className="w-3.5 h-3.5" /> {t('discard')}
                </button>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

// ── Reviewer Notes Panel ──────────────────────────────────────────────────

function ReviewerNotesPanel({
  manuscriptId,
  totalComments,
  acceptedCount,
  rejectedCount,
  editedCount,
}: {
  manuscriptId: string;
  totalComments: number;
  acceptedCount: number;
  rejectedCount: number;
  editedCount: number;
}) {
  const t = useTranslations('manuscripts.workspace');
  const [notes, setNotes] = useState('');
  const [recommendation, setRecommendation] = useState('');
  const [isExporting, setIsExporting] = useState(false);
  const [exportMsg, setExportMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const pendingCount = totalComments - acceptedCount - rejectedCount - editedCount;
  const progressPct = totalComments > 0 ? ((totalComments - pendingCount) / totalComments) * 100 : 0;

  const handleExport = async (format: ExportFormat) => {
    setIsExporting(true);
    setExportMsg(null);
    try {
      const res = await reviewActionsApi.exportReview(manuscriptId, format);
      const blob = new Blob([res.data as BlobPart], { type: EXPORT_FORMATS[format].mime });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `review_${manuscriptId}.${EXPORT_FORMATS[format].ext}`;
      a.click();
      URL.revokeObjectURL(url);
      setExportMsg({ ok: true, text: t('downloaded') });
      setTimeout(() => setExportMsg(null), 3000);
    } catch {
      setExportMsg({ ok: false, text: t('exportFailed') });
    } finally {
      setIsExporting(false);
    }
  };

  return (
    <div className="space-y-4">
      {/* Progress */}
      <div className="rounded-md p-4 border bg-surface-sunken border-border">
        <p className="text-xs font-semibold text-text mb-3">{t('progress')}</p>
        <div className="rounded-full h-1.5 mb-3 bg-border">
          <div
            className={`h-1.5 rounded-full transition-[width,background-color] duration-[260ms] ease-(--motion-ease-out) ${progressPct === 100 ? 'bg-success' : 'bg-brand'}`}
            style={{ width: `${progressPct}%` }}
          />
        </div>
        <div className="grid grid-cols-2 gap-2 text-xs">
          {[
            { label: t('status.accepted'), count: acceptedCount, color: 'text-success' },
            { label: t('status.edited'), count: editedCount, color: 'text-info' },
            { label: t('status.rejected'), count: rejectedCount, color: 'text-danger' },
            { label: t('status.pending'), count: pendingCount, color: 'text-text-muted' },
          ].map(({ label, count, color }) => (
            <div key={label} className="flex justify-between">
              <span className="text-text-muted">{label}</span>
              <span className={`font-semibold tabular-nums ${color}`}>{count}</span>
            </div>
          ))}
        </div>
      </div>

      {/* Recommendation */}
      <div className="rounded-md p-4 border bg-surface-sunken border-border">
        <label className="text-xs font-semibold text-text mb-2 block">{t('finalRecommendation')}</label>
        <select
          value={recommendation}
          onChange={(e) => setRecommendation(e.target.value)}
          className="input-base"
        >
          <option value="">{t('selectRecommendation')}</option>
          <option value="accept">{t('recommendations.accept')}</option>
          <option value="minor_revision">{t('recommendations.minor_revision')}</option>
          <option value="major_revision">{t('recommendations.major_revision')}</option>
          <option value="reject">{t('recommendations.reject')}</option>
        </select>
      </div>

      {/* Personal notes */}
      <div className="rounded-md p-4 border bg-surface-sunken border-border">
        <label className="text-xs font-semibold text-text mb-2 block">{t('notes')}</label>
        <textarea
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          placeholder={t('notesPlaceholder')}
          rows={5}
          className="w-full text-sm rounded-md p-2.5 resize-none focus:outline-none bg-surface-sunken text-text border border-border"
        />
        <p className="text-xs mt-1 text-text-subtle">{t('notesHelp')}</p>
      </div>

      {/* Export */}
      <div className="rounded-md p-4 border bg-surface-sunken border-border">
        <p className="text-xs font-semibold text-text mb-3">{t('export')}</p>
        <div className="flex flex-col gap-2">
          {(Object.keys(EXPORT_FORMATS) as ExportFormat[]).map((fmt) => (
            <button
              key={fmt}
              onClick={() => handleExport(fmt)}
              disabled={isExporting}
              className="btn-secondary px-3"
            >
              <DocumentArrowDownIcon className="w-4 h-4" />
              {t(`formats.${fmt}`)}
            </button>
          ))}
        </div>
        {exportMsg && (
          <p className={`text-xs mt-2 text-center ${exportMsg.ok ? 'text-success' : 'text-danger'}`}>
            {exportMsg.text}
          </p>
        )}
      </div>
    </div>
  );
}

// ── Main Page ─────────────────────────────────────────────────────────────

export default function ReviewWorkspacePage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations('manuscripts.workspace');
  const [manuscript, setManuscript] = useState<ManuscriptDetail | null>(null);
  const [comments, setComments] = useState<ReviewCommentRead[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [highlightedQuote, setHighlightedQuote] = useState<string | undefined>();
  const [highlightedCommentId, setHighlightedCommentId] = useState<string | undefined>();
  const [filterAgent, setFilterAgent] = useState('');
  const [filterStatus, setFilterStatus] = useState('');
  const [activeJobId, setActiveJobId] = useState<string | undefined>();
  const [pdfUrl, setPdfUrl] = useState<string | undefined>();

  const loadData = useCallback(async () => {
    try {
      const [msRes, commentsRes] = await Promise.all([
        manuscriptsApi.get(id),
        reviewActionsApi.listComments(id),
      ]);
      setManuscript(msRes.data);
      setComments(commentsRes.data);

      // Check for running job
      const running = msRes.data.ai_jobs.find(
        (j) => j.status === 'RUNNING' || j.status === 'PENDING'
      );
      setActiveJobId(running?.id);
      setPdfUrl(msRes.data.download_url);
    } catch { /* handle 404 */ }
    finally { setIsLoading(false); }
  }, [id]);

  useEffect(() => { loadData(); }, [loadData]);

  const handleStatusChange = async (commentId: string, status: CommentStatus) => {
    await reviewActionsApi.updateComment(commentId, { status });
    setComments((prev) => prev.map((c) => c.id === commentId ? { ...c, status } : c));
  };

  const handleContentEdit = async (commentId: string, content: string) => {
    await reviewActionsApi.updateComment(commentId, { content, status: 'edited' });
    setComments((prev) => prev.map((c) => c.id === commentId ? { ...c, content, status: 'edited' } : c));
  };

  const handleNoteChange = async (commentId: string, reviewer_note: string) => {
    await reviewActionsApi.updateComment(commentId, { reviewer_note });
    setComments((prev) => prev.map((c) => c.id === commentId ? { ...c, reviewer_note } : c));
  };

  const handleHighlight = (commentId: string, quote?: string) => {
    setHighlightedCommentId(commentId);
    setHighlightedQuote(quote);
  };

  const filteredComments = comments.filter((c) => {
    if (filterAgent && c.agent_name !== filterAgent) return false;
    if (filterStatus && c.status !== filterStatus) return false;
    return true;
  });

  const acceptedCount = comments.filter((c) => c.status === 'accepted').length;
  const rejectedCount = comments.filter((c) => c.status === 'rejected').length;
  const editedCount = comments.filter((c) => c.status === 'edited').length;

  // Unique agents in this review
  const agents = [...new Set(comments.map((c) => c.agent_name).filter(Boolean))] as string[];

  if (isLoading) {
    return (
      <div className="page-wide">
        <div className="skeleton h-6 w-32 rounded mb-6" />
        <div className="grid grid-cols-3 gap-6">
          {[1, 2, 3].map((i) => <div key={i} className="skeleton h-96 rounded-md" />)}
        </div>
      </div>
    );
  }

  if (!manuscript) {
    return (
      <div className="p-4 sm:p-8 text-center">
        <p className="text-text">{t('notFound')}</p>
        <Link href="/dashboard" className="btn-secondary mt-4 inline-block">{t('back')}</Link>
      </div>
    );
  }

  return (
    <div className="flex flex-col h-screen overflow-hidden bg-bg">
      {/* Top bar */}
      <header className="flex items-center gap-3 px-6 py-3 border-b flex-shrink-0 bg-surface-sunken border-border">
        <Link href={`/dashboard/manuscripts/${id}`} className="btn-ghost px-2 py-2 flex-shrink-0" aria-label={t('backToManuscript')}>
          <ArrowLeftIcon className="w-4 h-4" aria-hidden />
        </Link>
        <div className="flex-1 min-w-0">
          <h1 className="font-display font-semibold text-text truncate text-sm">
            {manuscript.title || manuscript.original_filename}
          </h1>
          <p className="text-xs text-text-muted">{t('title')}</p>
        </div>
        {/* Filter toolbar */}
        <div className="flex items-center gap-2 flex-shrink-0">
          <select
            value={filterAgent}
            onChange={(e) => setFilterAgent(e.target.value)}
            className="text-xs rounded-md px-2.5 py-1.5 focus:outline-none bg-surface-sunken text-text border border-border"
          >
            <option value="">{t('allAgents')}</option>
            {agents.map((a) => (
              <option key={a} value={a}>{agentMeta[a] ? t(`agents.${a}`) : a}</option>
            ))}
          </select>
          <select
            value={filterStatus}
            onChange={(e) => setFilterStatus(e.target.value)}
            className="text-xs rounded-md px-2.5 py-1.5 focus:outline-none bg-surface-sunken text-text border border-border"
          >
            <option value="">{t('allStatus')}</option>
            <option value="pending">{t('status.pending')}</option>
            <option value="accepted">{t('status.accepted')}</option>
            <option value="edited">{t('status.edited')}</option>
            <option value="rejected">{t('status.rejected')}</option>
          </select>
        </div>
      </header>

      {/* Three-column workspace */}
      <div className="flex flex-1 overflow-hidden">

        {/* ── Left: PDF Viewer ─────────────────────────────── */}
        <div className="w-[38%] flex-shrink-0 border-r flex flex-col overflow-hidden border-border">
          <div className="px-4 py-2 border-b flex-shrink-0 bg-surface-sunken border-border">
            <p className="text-xs font-semibold text-text">{t('pdf')}</p>
            {highlightedQuote && (
              <p className="text-xs mt-0.5 truncate italic text-brand">
                {t('highlighting', { quote: highlightedQuote.slice(0, 60) })}
              </p>
            )}
          </div>
          <div className="flex-1 overflow-hidden">
            {pdfUrl ? (
              <iframe
                src={`${pdfUrl}#search=${encodeURIComponent(highlightedQuote || '')}`}
                className="w-full h-full border-0 bg-surface-sunken"
                title={t('pdf')}
              />
            ) : (
              <div className="flex flex-col items-center justify-center h-full gap-3 text-text-subtle">
                <DocumentArrowDownIcon className="w-12 h-12" />
                <p className="text-sm">{t('noPreview')}</p>
                <p className="text-xs text-center text-text-subtle">
                  {t.rich('previewHelp', { br: () => <br /> })}
                </p>
              </div>
            )}
          </div>
        </div>

        {/* ── Center: AI Comments ───────────────────────────── */}
        <div className="flex-1 flex flex-col overflow-hidden border-r border-border">
          <div className="px-4 py-2 border-b flex-shrink-0 flex items-center justify-between bg-surface-sunken border-border">
            <p className="text-xs font-semibold text-text">
              {t('comments')}
              <span className="ml-2 text-xs font-normal text-text-muted">
                {t('shown', { shown: filteredComments.length, total: comments.length })}
              </span>
            </p>
          </div>
          <div className="flex-1 overflow-y-auto px-3 py-3 space-y-3">
            {activeJobId && (
              <AgentProgressPanel
                jobId={activeJobId}
                onDone={loadData}
              />
            )}
            {filteredComments.length === 0 && !activeJobId ? (
              <div className="flex flex-col items-center justify-center h-32 gap-2 text-text-subtle">
                <InformationCircleIcon className="w-8 h-8" />
                <p className="text-sm text-center">
                  {comments.length === 0 ? t('noComments') : t('noMatch')}
                </p>
              </div>
            ) : (
              filteredComments.map((comment) => (
                <CommentCard
                  key={comment.id}
                  comment={comment}
                  isHighlighted={highlightedCommentId === comment.id}
                  onHighlight={(quote) => handleHighlight(comment.id, quote)}
                  onStatusChange={(status) => handleStatusChange(comment.id, status)}
                  onContentEdit={(content) => handleContentEdit(comment.id, content)}
                  onNoteChange={(note) => handleNoteChange(comment.id, note)}
                />
              ))
            )}
          </div>
        </div>

        {/* ── Right: Reviewer Notes + Export ────────────────── */}
        <div className="w-64 flex-shrink-0 flex flex-col overflow-hidden">
          <div className="px-4 py-2 border-b flex-shrink-0 bg-surface-sunken border-border">
            <p className="text-xs font-semibold text-text">{t('panel')}</p>
          </div>
          <div className="flex-1 overflow-y-auto px-3 py-3">
            <ReviewerNotesPanel
              manuscriptId={id}
              totalComments={comments.length}
              acceptedCount={acceptedCount}
              rejectedCount={rejectedCount}
              editedCount={editedCount}
            />
          </div>
        </div>
      </div>
    </div>
  );
}
