import { useRef, useState, type DragEvent } from 'react';
import {
  AlertCircle,
  BookOpen,
  FileCode,
  FileSpreadsheet,
  FileText,
  Globe,
  Loader2,
  Target,
  Trash2,
  Upload,
} from 'lucide-react';
import { detectSourceType, fileToBase64 } from '../lib/api';
import type { Bucket, IngestedItem, IngestRequest, SourceType } from '../types/api';

type InputMode = 'file' | 'text' | 'url';

interface IngestionPanelProps {
  ingestedItems: IngestedItem[];
  selectedTargetName: string | null;
  onSelectTarget: (filename: string) => void;
  onIngest: (payload: IngestRequest, displayName: string) => Promise<void>;
  onClearItems: () => void;
  isIngesting: boolean;
  ingestError: string | null;
}

const ACCEPTED_EXTENSIONS = '.pdf,.docx,.md,.markdown,.txt,.csv,.json';

function formatBadgeColor(sourceType: SourceType): string {
  switch (sourceType) {
    case 'pdf':
      return 'bg-rose-50 text-rose-700 border-rose-200';
    case 'docx':
      return 'bg-blue-50 text-blue-700 border-blue-200';
    case 'markdown':
      return 'bg-slate-100 text-slate-700 border-slate-200';
    case 'csv':
      return 'bg-emerald-50 text-emerald-700 border-emerald-200';
    case 'json':
      return 'bg-amber-50 text-amber-800 border-amber-200';
    case 'url':
      return 'bg-purple-50 text-purple-700 border-purple-200';
    default:
      return 'bg-slate-100 text-slate-700 border-slate-200';
  }
}

function formatIcon(sourceType: SourceType) {
  switch (sourceType) {
    case 'csv':
      return <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-600" />;
    case 'json':
      return <FileCode className="h-3.5 w-3.5 text-amber-600" />;
    case 'url':
      return <Globe className="h-3.5 w-3.5 text-purple-600" />;
    default:
      return <FileText className="h-3.5 w-3.5 text-slate-500" />;
  }
}

export function IngestionPanel({
  ingestedItems,
  selectedTargetName,
  onSelectTarget,
  onIngest,
  onClearItems,
  isIngesting,
  ingestError,
}: IngestionPanelProps) {
  const [bucket, setBucket] = useState<Bucket>('reference');
  const [mode, setMode] = useState<InputMode>('file');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  const [rawText, setRawText] = useState('');
  const [textFilename, setTextFilename] = useState('');
  const [textSourceType, setTextSourceType] = useState<'markdown' | 'text'>('markdown');
  const [urlInput, setUrlInput] = useState('');

  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const referenceItems = ingestedItems.filter((item) => item.bucket === 'reference');
  const targetItems = ingestedItems.filter((item) => item.bucket === 'target');

  const handleFileSelection = (file: File | undefined) => {
    setLocalError(null);
    if (!file) return;
    const detected = detectSourceType(file.name);
    if (!detected) {
      setLocalError(
        `Unsupported file type for "${file.name}". Supported: PDF, DOCX, MD, TXT, CSV, JSON.`
      );
      return;
    }
    setSelectedFile(file);
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(false);
    handleFileSelection(e.dataTransfer.files?.[0]);
  };

  const handleSubmit = async () => {
    setLocalError(null);

    if (mode === 'file') {
      if (!selectedFile) {
        setLocalError('Select or drop a file to ingest.');
        return;
      }
      const sourceType = detectSourceType(selectedFile.name);
      if (!sourceType) {
        setLocalError('Unsupported file extension.');
        return;
      }
      try {
        const base64 = await fileToBase64(selectedFile);
        await onIngest(
          {
            bucket,
            source_type: sourceType,
            filename: selectedFile.name,
            file_base64: base64,
          },
          selectedFile.name
        );
        setSelectedFile(null);
        if (fileInputRef.current) fileInputRef.current.value = '';
      } catch (err) {
        setLocalError(err instanceof Error ? err.message : 'Failed to ingest file.');
      }
      return;
    }

    if (mode === 'text') {
      const trimmed = rawText.trim();
      if (!trimmed) {
        setLocalError('Paste text or Markdown content before ingesting.');
        return;
      }
      const displayName =
        textFilename.trim() ||
        `${bucket}-${textSourceType === 'markdown' ? 'notes.md' : 'notes.txt'}`;
      try {
        await onIngest(
          {
            bucket,
            source_type: textSourceType,
            filename: displayName,
            raw_text: trimmed,
          },
          displayName
        );
        setRawText('');
        setTextFilename('');
      } catch {
        // Error surfaced by parent state
      }
      return;
    }

    const trimmedUrl = urlInput.trim();
    if (!trimmedUrl || !/^https?:\/\//i.test(trimmedUrl)) {
      setLocalError('Enter a valid http:// or https:// URL.');
      return;
    }
    try {
      await onIngest(
        {
          bucket,
          source_type: 'url',
          filename: trimmedUrl,
          url: trimmedUrl,
        },
        trimmedUrl
      );
      setUrlInput('');
    } catch {
      // Error surfaced by parent state
    }
  };

  const activeError = localError || ingestError;

  return (
    <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="border-b border-slate-100 px-4 py-3 sm:px-5">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">1. Ingest Sources</h2>
            <p className="text-xs text-slate-500">
              Index into separate OpenSearch buckets via{' '}
              <code className="rounded bg-slate-100 px-1 py-0.5 font-mono text-[11px] text-slate-700">
                POST /api/ingest
              </code>
            </p>
          </div>
          {ingestedItems.length > 0 && (
            <button
              type="button"
              onClick={onClearItems}
              title="Clear session list (does not delete OpenSearch index)"
              className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-md px-2 py-1 text-[11px] font-medium text-slate-500 transition hover:bg-slate-100 hover:text-slate-700"
            >
              <Trash2 className="h-3 w-3" />
              Clear list
            </button>
          )}
        </div>

        {/* Bucket Selector Segmented Toggle */}
        <div className="mt-3 grid grid-cols-2 rounded-lg bg-slate-100 p-1">
          <button
            type="button"
            onClick={() => setBucket('reference')}
            className={`inline-flex items-center justify-center gap-1.5 rounded-md px-2.5 py-2 text-xs font-semibold transition ${
              bucket === 'reference'
                ? 'bg-white text-slate-900 shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <BookOpen className="h-3.5 w-3.5 text-blue-600" />
            <span>Reference Knowledge Base</span>
          </button>
          <button
            type="button"
            onClick={() => setBucket('target')}
            className={`inline-flex items-center justify-center gap-1.5 rounded-md px-2.5 py-2 text-xs font-semibold transition ${
              bucket === 'target'
                ? 'bg-white text-slate-900 shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <Target className="h-3.5 w-3.5 text-indigo-600" />
            <span>Target Input</span>
          </button>
        </div>
      </div>

      <div className="space-y-4 p-4 sm:p-5">
        {/* Input Mode Tabs */}
        <div className="flex border-b border-slate-200 text-xs font-medium">
          {(
            [
              { id: 'file', label: 'File Upload' },
              { id: 'text', label: 'Paste Text / Markdown' },
              { id: 'url', label: 'Live URL' },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => {
                setMode(tab.id);
                setLocalError(null);
              }}
              className={`-mb-px border-b-2 px-3 py-2 transition ${
                mode === tab.id
                  ? 'border-slate-900 text-slate-900'
                  : 'border-transparent text-slate-500 hover:text-slate-700'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {/* File Upload Mode */}
        {mode === 'file' && (
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={handleDrop}
            onClick={() => fileInputRef.current?.click()}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                fileInputRef.current?.click();
              }
            }}
            className={`flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed px-4 py-6 text-center transition ${
              isDragging
                ? 'border-blue-500 bg-blue-50/70'
                : selectedFile
                ? 'border-emerald-300 bg-emerald-50/50'
                : 'border-slate-300 bg-slate-50/60 hover:border-slate-400 hover:bg-slate-50'
            }`}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept={ACCEPTED_EXTENSIONS}
              className="hidden"
              onChange={(e) => handleFileSelection(e.target.files?.[0])}
            />
            <Upload
              className={`mb-2 h-6 w-6 ${
                selectedFile ? 'text-emerald-600' : 'text-slate-400'
              }`}
            />
            {selectedFile ? (
              <>
                <p className="text-xs font-semibold text-slate-900">{selectedFile.name}</p>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  Detected:{' '}
                  <span className="font-mono font-medium uppercase">
                    {detectSourceType(selectedFile.name)}
                  </span>{' '}
                  · {(selectedFile.size / 1024).toFixed(1)} KB · Click to change
                </p>
              </>
            ) : (
              <>
                <p className="text-xs font-medium text-slate-700">
                  Drop a file here or <span className="font-semibold text-blue-600">browse</span>
                </p>
                <p className="mt-1 text-[11px] text-slate-500">
                  Supports .pdf, .docx, .md, .txt, .csv, .json
                </p>
              </>
            )}
          </div>
        )}

        {/* Paste Text Mode */}
        {mode === 'text' && (
          <div className="space-y-2.5">
            <div className="flex gap-2">
              <input
                type="text"
                value={textFilename}
                onChange={(e) => setTextFilename(e.target.value)}
                placeholder={
                  bucket === 'reference' ? 'official-brief.md (optional)' : 'draft-announcement.md (optional)'
                }
                className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
              />
              <select
                value={textSourceType}
                onChange={(e) => setTextSourceType(e.target.value as 'markdown' | 'text')}
                aria-label="Text format"
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
              >
                <option value="markdown">Markdown</option>
                <option value="text">Plain Text</option>
              </select>
            </div>
            <textarea
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              rows={5}
              placeholder={
                bucket === 'reference'
                  ? 'Paste official brief, policy, dates, or rules…'
                  : 'Paste the draft announcement, schedule, or doc to validate…'
              }
              className="w-full resize-y rounded-lg border border-slate-300 p-3 font-mono text-xs text-slate-900 placeholder:font-sans placeholder:text-slate-400 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
            />
          </div>
        )}

        {/* Live URL Mode */}
        {mode === 'url' && (
          <div className="space-y-2">
            <div className="relative">
              <Globe className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                type="url"
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder="https://example.com/event-rules"
                className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
              />
            </div>
            <p className="text-[11px] text-slate-500">
              Scrapes webpage to Markdown via FireCrawl before embedding into{' '}
              <span className="font-mono font-medium">{bucket}</span>.
            </p>
          </div>
        )}

        {activeError && (
          <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600" />
            <span className="break-words">{activeError}</span>
          </div>
        )}

        <button
          type="button"
          onClick={handleSubmit}
          disabled={isIngesting}
          className="inline-flex w-full items-center justify-center gap-2 rounded-lg border border-slate-900 bg-white px-4 py-2 text-xs font-semibold text-slate-900 shadow-sm transition hover:bg-slate-900 hover:text-white disabled:cursor-not-allowed disabled:opacity-60"
        >
          {isIngesting ? (
            <>
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Embedding &amp; Indexing into {bucket}…
            </>
          ) : (
            <>
              <Upload className="h-3.5 w-3.5" />
              Ingest into {bucket === 'reference' ? 'Reference Docs' : 'Target Inputs'}
            </>
          )}
        </button>

        {/* Grouped Ingested Items */}
        <div className="space-y-3 border-t border-slate-100 pt-3">
          <div>
            <div className="mb-1.5 flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <span className="inline-flex items-center gap-1.5">
                <BookOpen className="h-3 w-3 text-blue-600" />
                Reference Docs
              </span>
              <span className="tabular-nums text-slate-400">{referenceItems.length}</span>
            </div>
            {referenceItems.length === 0 ? (
              <p className="rounded-md bg-slate-50 px-2.5 py-2 text-[11px] text-slate-400">
                No reference docs ingested yet.
              </p>
            ) : (
              <ul className="space-y-1.5">
                {referenceItems.map((item) => (
                  <li
                    key={item.id}
                    className="flex items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50/70 px-2.5 py-1.5"
                  >
                    <div className="flex min-w-0 items-center gap-2">
                      {formatIcon(item.sourceType)}
                      <span className="truncate text-xs font-medium text-slate-800" title={item.displayName}>
                        {item.displayName}
                      </span>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      <span
                        className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-medium uppercase ${formatBadgeColor(
                          item.sourceType
                        )}`}
                      >
                        {item.sourceType}
                      </span>
                      <span className="tabular-nums text-[11px] text-slate-500">
                        {item.chunks} {item.chunks === 1 ? 'chunk' : 'chunks'}
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div>
            <div className="mb-1.5 flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <span className="inline-flex items-center gap-1.5">
                <Target className="h-3 w-3 text-indigo-600" />
                Target Inputs
              </span>
              <span className="tabular-nums text-slate-400">{targetItems.length}</span>
            </div>
            {targetItems.length === 0 ? (
              <p className="rounded-md bg-slate-50 px-2.5 py-2 text-[11px] text-slate-400">
                No target inputs ingested yet.
              </p>
            ) : (
              <ul className="space-y-1.5">
                {targetItems.map((item) => {
                  const isSelected = selectedTargetName === item.displayName;
                  return (
                    <li key={item.id}>
                      <button
                        type="button"
                        onClick={() => onSelectTarget(item.displayName)}
                        className={`flex w-full items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-left transition ${
                          isSelected
                            ? 'border-indigo-400 bg-indigo-50 ring-1 ring-indigo-300'
                            : 'border-indigo-100 bg-indigo-50/40 hover:border-indigo-300'
                        }`}
                      >
                        <div className="flex min-w-0 items-center gap-2">
                          {formatIcon(item.sourceType)}
                          <span
                            className="truncate text-xs font-medium text-slate-800"
                            title={item.displayName}
                          >
                            {item.displayName}
                          </span>
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          <span
                            className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-medium uppercase ${formatBadgeColor(
                              item.sourceType
                            )}`}
                          >
                            {item.sourceType}
                          </span>
                          <span className="tabular-nums text-[11px] text-slate-500">
                            {item.chunks} {item.chunks === 1 ? 'chunk' : 'chunks'}
                          </span>
                        </div>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
