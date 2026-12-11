'use client';

import { useState, useEffect, useRef } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { aiProvidersApi, apiErrorMessage, manuscriptsApi } from '@/lib/api';
import { personalAiBlock, refusalMessage, refusalReason } from '@/lib/ai-runs';

type Step = 'upload' | 'extracting' | 'review_metadata' | 'submit';

export default function ManuscriptWizard() {
  const router = useRouter();
  const t = useTranslations('manuscripts.wizard');
  const tai = useTranslations('ai');
  const tnav = useTranslations('nav.items');
  const [currentStep, setCurrentStep] = useState<Step>('upload');
  const [manuscriptId, setManuscriptId] = useState<string | null>(null);
  
  // Metadata state
  const [title, setTitle] = useState('');
  const [abstract, setAbstract] = useState('');
  const [keywords, setKeywords] = useState('');
  const [authors, setAuthors] = useState<{name: string, email?: string}[]>([]);
  
  const [isUploading, setIsUploading] = useState(false);
  const [uploadError, setUploadError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Check AI can run before anything is uploaded: undefined while checking,
  // then the refusal reason or null. If the check fails, let the server decide.
  const [aiBlock, setAiBlock] = useState<'ai-disabled' | 'no-key' | null | undefined>(undefined);
  useEffect(() => {
    let cancelled = false;
    aiProvidersApi
      .list()
      .then((res) => { if (!cancelled) setAiBlock(personalAiBlock(res.data)); })
      .catch(() => { if (!cancelled) setAiBlock(null); });
    return () => { cancelled = true; };
  }, []);

  // ── Step 1: Upload ────────────────────────────────────────────────────────
  const handleUpload = async (file: File) => {
    if (file.type !== 'application/pdf') {
      setUploadError(t('pdfOnly'));
      return;
    }
    if (file.size > 50 * 1024 * 1024) {
      setUploadError(t('tooBig'));
      return;
    }
    
    setUploadError('');
    setIsUploading(true);

    try {
      // 1. Upload the file
      const res = await manuscriptsApi.upload(file);
      const newId = res.data.id;
      setManuscriptId(newId);
      
      // 2. Start metadata extraction
      await manuscriptsApi.extractMetadata(newId);
      
      // 3. Move to extracting step
      setCurrentStep('extracting');
    } catch (err: unknown) {
      console.error('Upload failed:', err);
      setUploadError(refusalMessage(err, tai) ?? apiErrorMessage(err, t('uploadFailed')));
    } finally {
      setIsUploading(false);
    }
  };

  // ── Step 2: Polling for Extraction ────────────────────────────────────────
  useEffect(() => {
    let timeoutId: NodeJS.Timeout;

    const pollMetadata = async () => {
      if (!manuscriptId || currentStep !== 'extracting') return;

      try {
        const res = await manuscriptsApi.get(manuscriptId);
        const extractJob = res.data.ai_jobs?.find(j => j.job_type === 'METADATA_EXTRACT');

        if (extractJob?.status === 'SUCCESS' && extractJob.result) {
          const r = extractJob.result;
          setTitle(r.title || '');
          setAbstract(r.abstract || '');
          setKeywords(Array.isArray(r.keywords) ? r.keywords.join(', ') : '');
          setAuthors(Array.isArray(r.authors) ? r.authors : []);
          setCurrentStep('review_metadata');
          return;
        } else if (extractJob?.status === 'FAILED') {
          // If extraction fails, we still let them manually fill it out
          setCurrentStep('review_metadata');
          return;
        }

        // Continue polling
        timeoutId = setTimeout(pollMetadata, 3000);
      } catch (err) {
        console.error('Polling error:', err);
        timeoutId = setTimeout(pollMetadata, 5000);
      }
    };

    pollMetadata();
    return () => clearTimeout(timeoutId);
  }, [manuscriptId, currentStep]);

  // ── Step 3: Save Metadata ─────────────────────────────────────────────────
  const handleSaveMetadata = async () => {
    if (!manuscriptId) return;
    setIsSubmitting(true);
    try {
      await manuscriptsApi.update(manuscriptId, {
        title,
        abstract,
        keywords: keywords.split(',').map(k => k.trim()).filter(Boolean),
        authors,
      });
      setCurrentStep('submit');
    } catch (err) {
      console.error('Save metadata error', err);
      alert(t('saveFailed'));
    } finally {
      setIsSubmitting(false);
    }
  };

  // ── Step 4: Final Submit ──────────────────────────────────────────────────
  const handleFinalSubmit = async () => {
    if (!manuscriptId) return;
    setIsSubmitting(true);
    try {
      await manuscriptsApi.startReview(manuscriptId);
      router.push(`/dashboard/manuscripts/${manuscriptId}/review`);
    } catch (err) {
      console.error('Start review error', err);
      alert(refusalMessage(err, tai) ?? t('reviewFailed'));
      setIsSubmitting(false);
    }
  };

  return (
    <div className="max-w-3xl mx-auto py-8 text-text">
      {/* Stepper Header */}
      <div className="flex items-center justify-between mb-8">
        <StepIndicator step={1} currentStep={currentStep} label={t('stepUpload')} 
          active={currentStep === 'upload'} 
          completed={currentStep !== 'upload'} />
        <div className="flex-1 h-px mx-4 bg-border" />
        <StepIndicator step={2} currentStep={currentStep} label={t('stepMetadata')} 
          active={currentStep === 'extracting' || currentStep === 'review_metadata'} 
          completed={currentStep === 'submit'} />
        <div className="flex-1 h-px mx-4 bg-border" />
        <StepIndicator step={3} currentStep={currentStep} label={t('stepReview')} 
          active={currentStep === 'submit'} 
          completed={false} />
      </div>

      {/* Step Content */}
      <div className="border border-border bg-surface rounded-md p-8">

        {currentStep === 'upload' && aiBlock === undefined && (
          <p className="text-text-muted text-center py-12" aria-busy="true">{tai('loading')}</p>
        )}

        {currentStep === 'upload' && aiBlock && (
          <div role="alert" className="notice notice-danger">
            <span>
              {refusalReason(aiBlock, tai)}
              {aiBlock === 'no-key' && (
                <>
                  {' '}
                  <Link href="/dashboard/providers" className="underline underline-offset-4">
                    {tnav('providers')}
                  </Link>
                </>
              )}
            </span>
          </div>
        )}

        {currentStep === 'upload' && aiBlock === null && (
          <div className="space-y-6">
            <div className="text-center">
              <h2 className="text-2xl font-semibold mb-2">{t('uploadTitle')}</h2>
              <p className="text-text-muted">{t('uploadHelp')}</p>
            </div>
            
            <div
              className={`border-2 border-dashed rounded-md p-12 text-center transition-colors cursor-pointer flex flex-col items-center justify-center min-h-[300px]
                ${isDragging ? 'border-brand bg-brand/5' : 'border-border hover:border-brand/50 hover:bg-surface-hover'}
                ${isUploading ? 'opacity-50 cursor-not-allowed pointer-events-none' : ''}
              `}
              onDragOver={(e) => { e.preventDefault(); setIsDragging(true); }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setIsDragging(false);
                const file = e.dataTransfer.files[0];
                if (file) handleUpload(file);
              }}
              onClick={() => !isUploading && fileInputRef.current?.click()}
            >
              <input 
                ref={fileInputRef}
                type="file"
                accept=".pdf"
                onChange={(e) => { const f = e.target.files?.[0]; if (f) handleUpload(f); }}
                className="hidden" 
              />
              
              {isUploading ? (
                <div className="flex flex-col items-center text-brand">
                  <div className="w-12 h-12 border-4 border-brand border-t-transparent rounded-full animate-spin mb-4" />
                  <p className="text-lg font-medium">{t('uploading')}</p>
                  <p className="text-sm opacity-80 mt-2 text-text-muted">{t('uploadingHelp')}</p>
                </div>
              ) : (
                <>
                  <div className="w-16 h-16 rounded-full bg-brand/5 flex items-center justify-center mb-6">
                     <svg className="w-8 h-8 text-brand" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12" />
                      </svg>
                  </div>
                  <h3 className="text-xl font-medium mb-2">
                    {isDragging ? t('drop') : t('drag')}
                  </h3>
                  <p className="text-text-muted mb-6">
                    {t('browse')}
                  </p>
                  <button className="px-4 py-2 border border-border rounded-md pointer-events-none">
                    {t('select')}
                  </button>
                </>
              )}
            </div>

            {uploadError && (
              <div className="p-4 bg-danger/10 text-danger text-sm rounded-md flex items-center gap-2 border border-danger/30">
                <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                </svg>
                {uploadError}
              </div>
            )}
          </div>
        )}

        {currentStep === 'extracting' && (
          <div className="py-20 flex flex-col items-center justify-center text-center">
            <div className="w-16 h-16 relative mb-6">
              <div className="absolute inset-0 rounded-full border-4 border-brand/20"></div>
              <div className="absolute inset-0 rounded-full border-4 border-brand border-t-transparent animate-spin"></div>
            </div>
            <h2 className="text-2xl font-semibold mb-2">{t('extracting')}</h2>
            <p className="text-text-muted max-w-sm">{t('extractingHelp')}</p>
          </div>
        )}

        {currentStep === 'review_metadata' && (
          <div className="space-y-6">
            <div>
              <h2 className="text-2xl font-semibold mb-2">{t('reviewTitle')}</h2>
              <p className="text-text-muted">{t('reviewHelp')}</p>
            </div>
            
            <div className="space-y-4">
              <div className="space-y-2 flex flex-col">
                <label htmlFor="title" className="text-sm font-medium">{t('title')}</label>
                <input 
                  id="title" 
                  value={title} 
                  onChange={(e: React.ChangeEvent<HTMLInputElement>) => setTitle(e.target.value)} 
                  placeholder={t('titlePlaceholder')}
                  className="px-3 py-2 bg-surface-sunken border border-border rounded-md text-text focus:outline-none focus:border-brand"
                />
              </div>
              
              <div className="space-y-2 flex flex-col">
                <label htmlFor="abstract" className="text-sm font-medium">{t('abstract')}</label>
                <textarea 
                  id="abstract" 
                  value={abstract} 
                  onChange={(e: React.ChangeEvent<HTMLTextAreaElement>) => setAbstract(e.target.value)} 
                  rows={6}
                  placeholder={t('abstractPlaceholder')}
                  className="px-3 py-2 bg-surface-sunken border border-border rounded-md text-text focus:outline-none focus:border-brand"
                />
              </div>

              <div className="space-y-2 flex flex-col">
                <label htmlFor="keywords" className="text-sm font-medium">{t('keywords')}</label>
                <input 
                  id="keywords" 
                  value={keywords} 
                  onChange={(e: React.ChangeEvent<HTMLInputElement>) => setKeywords(e.target.value)} 
                  placeholder={t('keywordsPlaceholder')}
                  className="px-3 py-2 bg-surface-sunken border border-border rounded-md text-text focus:outline-none focus:border-brand"
                />
              </div>
            </div>

            <div className="pt-4 flex justify-end">
              <button 
                onClick={handleSaveMetadata} 
                disabled={isSubmitting}
                className="flex items-center px-4 py-2 bg-brand hover:bg-brand-hover disabled:opacity-50 text-text rounded-md font-medium transition-colors"
              >
                {isSubmitting ? (
                  <div className="w-4 h-4 border-2 border-current border-t-transparent rounded-full animate-spin mr-2" />
                ) : null}
                {t('saveContinue')}
              </button>
            </div>
          </div>
        )}

        {currentStep === 'submit' && (
          <div className="space-y-6">
            <div className="text-center py-6">
              <div className="w-16 h-16 bg-success/10 rounded-full flex items-center justify-center mx-auto mb-6">
                 <svg className="w-8 h-8 text-success" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
                 </svg>
              </div>
              <h2 className="text-2xl font-semibold mb-2">{t('ready')}</h2>
              <p className="text-text-muted max-w-sm mx-auto">{t('readyHelp')}</p>
            </div>
            
            <div className="bg-surface-sunken p-4 rounded-md border border-border">
              <h3 className="font-medium mb-1 line-clamp-1">{title || t('untitled')}</h3>
              <p className="text-sm text-text-muted line-clamp-2">{abstract || t('noAbstract')}</p>
            </div>

            <div className="pt-4 flex justify-between items-center">
              <button 
                onClick={() => setCurrentStep('review_metadata')}
                className="px-4 py-2 text-text-muted hover:text-text transition-colors"
              >
                {t('backToMetadata')}
              </button>
              <button 
                onClick={handleFinalSubmit} 
                disabled={isSubmitting}
                className="flex items-center px-6 py-3 bg-brand hover:bg-brand-hover disabled:opacity-50 text-text rounded-md font-medium transition-colors"
              >
                {isSubmitting ? (
                  <div className="w-4 h-4 border-2 border-current border-t-transparent rounded-full animate-spin mr-2" />
                ) : null}
                {t('startReview')}
              </button>
            </div>
          </div>
        )}

      </div>
    </div>
  );
}

function StepIndicator({ step, label, active, completed }: { step: number, label: string, active: boolean, currentStep: Step, completed: boolean }) {
  return (
    <div className="flex flex-col items-center gap-2">
      <div className={`w-8 h-8 rounded-full flex items-center justify-center text-sm font-medium transition-colors
        ${active ? 'bg-brand text-text' : 
          completed ? 'bg-brand/10 text-brand' : 'bg-surface-sunken text-text-muted'}`}
      >
        {completed ? (
          <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
          </svg>
        ) : step}
      </div>
      <span className={`text-sm font-medium ${active ? 'text-text' : 'text-text-muted'}`}>
        {label}
      </span>
    </div>
  );
}
