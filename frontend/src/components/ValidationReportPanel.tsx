import { useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Copy,
  Download,
  ExternalLink,
  FileCode2,
  FileText,
  GitCompareArrows,
  Globe,
  Info,
  Layers,
  ShieldAlert,
  Sparkles,
} from 'lucide-react';
import { isHttpUrl } from '../lib/api';
import { buildMarkdownReport, buildSarifReport, computeReportDiff } from '../lib/export';
import type { Severity, ValidationReport } from '../types/api';

interface ValidationReportPanelProps {
  report: ValidationReport | null;
  previousReport: ValidationReport | null;
  isRunning: boolean;
  loadingStage: string;
}

function severityClasses(severity: Severity): string {
  switch (severity) {
    case 'high':
      return 'bg-rose-100 text-rose-800 border-rose-200';
    case 'medium':
      return 'bg-amber-100 text-amber-800 border-amber-200';
    default:
      return 'bg-slate-100 text-slate-700 border-slate-200';
  }
}

function routePillClasses(segment: string): string {
  const low = segment.toLowerCase();
  if (low.includes('firecrawl')) {
    return 'border-purple-200 bg-purple-50 text-purple-800';
  }
  if (low.includes('stagehand') || low.includes('browser')) {
    return 'border-teal-200 bg-teal-50 text-teal-800';
  }
  return 'border-blue-200 bg-blue-50 text-blue-800';
}

function routeIcon(segment: string) {
  const low = segment.toLowerCase();
  if (low.includes('firecrawl')) {
    return <Sparkles className="h-3.5 w-3.5 text-purple-600" />;
  }
  if (low.includes('stagehand') || low.includes('browser')) {
    return <Globe className="h-3.5 w-3.5 text-teal-600" />;
  }
  return <Layers className="h-3.5 w-3.5 text-blue-600" />;
}

function SourceCitation({ source }: { source: string }) {
  if (!source) return null;
  if (isHttpUrl(source)) {
    return (
      <a
        href={source}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex max-w-full items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-0.5 font-mono text-[11px] text-blue-700 transition hover:border-blue-300 hover:bg-blue-50"
      >
        <span className="truncate">{source}</span>
        <ExternalLink className="h-3 w-3 shrink-0" />
      </a>
    );
  }
  return (
    <span className="inline-flex max-w-full items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] text-slate-700">
      <FileText className="h-3 w-3 shrink-0 text-slate-400" />
      <span className="truncate">{source}</span>
    </span>
  );
}

function formatTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toISOString().slice(11, 19) + 'Z';
}

export function ValidationReportPanel({
  report,
  previousReport,
  isRunning,
  loadingStage,
}: ValidationReportPanelProps) {
  const [traceOpen, setTraceOpen] = useState(false);
  const [diffOpen, setDiffOpen] = useState(false);
  const [copiedMd, setCopiedMd] = useState(false);

  const handleCopyMarkdown = async () => {
    if (!report) return;
    try {
      await navigator.clipboard.writeText(buildMarkdownReport(report));
      setCopiedMd(true);
      window.setTimeout(() => setCopiedMd(false), 2000);
    } catch {
      // Clipboard API may be blocked in non-HTTPS contexts
    }
  };

  const triggerDownload = (filename: string, content: string, mime: string) => {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleDownloadJson = () => {
    if (!report) return;
    const slug = (report.target || 'draft').replace(/[^a-z0-9._-]+/gi, '-');
    triggerDownload(`validation-report-${slug}.json`, JSON.stringify(report, null, 2), 'application/json');
  };

  const handleDownloadSarif = () => {
    if (!report) return;
    const slug = (report.target || 'draft').replace(/[^a-z0-9._-]+/gi, '-');
    triggerDownload(
      `validation-report-${slug}.sarif`,
      JSON.stringify(buildSarifReport(report), null, 2),
      'application/sarif+json'
    );
  };

  if (isRunning) {
    const steps = [
      'Extracting structured claims & fields from Target Input',
      'Querying OpenSearch Reference Knowledge Base (k-NN)',
      'Running FireCrawl fallback for uncovered claims',
      'Verifying dynamic pages (if enabled)',
    ];
    return (
      <div className="flex min-h-[460px] flex-col items-center justify-center rounded-xl border border-slate-200 bg-white p-8 text-center shadow-sm">
        <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-slate-900/5">
          <div className="h-6 w-6 animate-spin rounded-full border-2 border-slate-900 border-t-transparent" />
        </div>
        <h3 className="text-base font-semibold text-slate-900">
          {loadingStage || 'Running Strands Validation Pipeline…'}
        </h3>
        <ul className="mt-5 w-full max-w-md space-y-2 text-left text-xs text-slate-600">
          {steps.map((s, idx) => (
            <li
              key={s}
              className="flex items-center gap-2.5 rounded-lg border border-slate-100 bg-slate-50 px-3 py-2"
            >
              <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-slate-200 text-[10px] font-bold text-slate-700">
                {idx + 1}
              </span>
              <span>{s}</span>
            </li>
          ))}
        </ul>
      </div>
    );
  }

  if (!report) {
    return (
      <div className="flex min-h-[460px] flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center">
        <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-xl bg-slate-100 text-slate-600">
          <ShieldAlert className="h-6 w-6" />
        </div>
        <h2 className="text-base font-semibold text-slate-900">Ready to validate</h2>
        <p className="mt-1 max-w-md text-xs leading-relaxed text-slate-500">
          Compare any draft announcement, schedule, or document against trusted reference sources
          and flag wrong dates, outdated rules, and missing details.
        </p>

        <div className="mt-6 grid w-full max-w-xl grid-cols-1 gap-3 text-left sm:grid-cols-3">
          {[
            {
              step: '1',
              title: 'Ingest Reference Docs',
              desc: 'Upload official briefs, PDFs, or URLs into the Reference bucket.',
            },
            {
              step: '2',
              title: 'Ingest Target Draft',
              desc: 'Add the draft announcement or schedule you want fact-checked.',
            },
            {
              step: '3',
              title: 'Run Validation',
              desc: 'Inspect Verified, Conflicts, Missing details, and Action Trace.',
            },
          ].map((item) => (
            <div
              key={item.step}
              className="rounded-lg border border-slate-200 bg-slate-50/70 p-3"
            >
              <div className="mb-1.5 inline-flex h-5 w-5 items-center justify-center rounded-full bg-slate-900 text-[11px] font-bold text-white">
                {item.step}
              </div>
              <p className="text-xs font-semibold text-slate-900">{item.title}</p>
              <p className="mt-1 text-[11px] leading-relaxed text-slate-500">{item.desc}</p>
            </div>
          ))}
        </div>

        <p className="mt-5 inline-flex items-center gap-1.5 text-[11px] font-medium text-indigo-700">
          <Sparkles className="h-3.5 w-3.5" />
          Tip: Click <span className="font-semibold">Load Golden Fixtures</span> in the header for a
          1-click demo.
        </p>
      </div>
    );
  }

  const routeSegments = report.route_taken
    .split('+')
    .map((s) => s.trim())
    .filter(Boolean);

  const verified = report.verified || [];
  const conflicts = report.conflicts_or_outdated || [];
  const missing = report.lacking_or_missing || [];
  const sources = report.sources || [];
  const trace = report.action_trace || [];

  return (
    <div className="space-y-4">
      {/* Summary Bar */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Route Taken
            </span>
            {routeSegments.length > 0 ? (
              routeSegments.map((seg, idx) => (
                <div key={`${seg}-${idx}`} className="inline-flex items-center gap-1.5">
                  {idx > 0 && <ArrowRight className="h-3 w-3 text-slate-300" />}
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold ${routePillClasses(
                      seg
                    )}`}
                  >
                    {routeIcon(seg)}
                    {seg}
                  </span>
                </div>
              ))
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-800">
                <Layers className="h-3.5 w-3.5 text-blue-600" />
                Local Docs
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 tabular-nums">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-800">
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
              {verified.length} Verified
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-200 bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-800">
              <ShieldAlert className="h-3.5 w-3.5 text-rose-600" />
              {conflicts.length} Conflicts
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-800">
              <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
              {missing.length} Missing
            </span>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2.5">
          <div className="flex flex-wrap items-center gap-2">
            {report.llm_provider_used && (
              <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[10px] font-medium text-slate-600">
                Engine: {report.llm_provider_used}
              </span>
            )}
            {report.persisted?.stored && (
              <span className="rounded-md bg-emerald-50 px-2 py-0.5 font-mono text-[10px] font-medium text-emerald-700">
                Saved to DynamoDB
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void handleCopyMarkdown()}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 transition hover:bg-slate-50"
            >
              {copiedMd ? (
                <Check className="h-3.5 w-3.5 text-emerald-600" />
              ) : (
                <Copy className="h-3.5 w-3.5 text-slate-500" />
              )}
              <span>{copiedMd ? 'Copied Markdown' : 'Copy Markdown'}</span>
            </button>
            <button
              type="button"
              onClick={handleDownloadJson}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 transition hover:bg-slate-50"
            >
              <Download className="h-3.5 w-3.5 text-slate-500" />
              <span>Download JSON</span>
            </button>
            <button
              type="button"
              onClick={handleDownloadSarif}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 transition hover:bg-slate-50"
            >
              <FileCode2 className="h-3.5 w-3.5 text-slate-500" />
              <span>Download SARIF</span>
            </button>
          </div>
        </div>
      </div>

      {/* Diff vs. Previous Run */}
      {previousReport && (() => {
        const diff = computeReportDiff(previousReport, report);
        return (
          <section className="overflow-hidden rounded-xl border border-indigo-200 bg-indigo-50/40">
            <button
              type="button"
              onClick={() => setDiffOpen((open) => !open)}
              className="flex w-full flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-left text-xs transition hover:bg-indigo-50"
            >
              <div className="flex items-center gap-2 font-semibold text-indigo-950">
                <GitCompareArrows className="h-4 w-4 text-indigo-600" />
                <span>Diff vs. Previous Run</span>
              </div>
              <div className="flex items-center gap-2 text-[11px] font-semibold tabular-nums">
                <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-emerald-800">
                  {diff.resolved.length} resolved
                </span>
                <span className="rounded-full bg-rose-100 px-2 py-0.5 text-rose-800">
                  {diff.added.length} new
                </span>
                <span className="rounded-full bg-slate-200 px-2 py-0.5 text-slate-700">
                  {diff.persistent.length} unchanged
                </span>
                {diffOpen ? (
                  <ChevronDown className="h-3.5 w-3.5 text-indigo-600" />
                ) : (
                  <ChevronRight className="h-3.5 w-3.5 text-indigo-600" />
                )}
              </div>
            </button>
            {diffOpen && (
              <div className="grid grid-cols-1 gap-3 border-t border-indigo-200 bg-white p-3 text-xs sm:grid-cols-3">
                <div>
                  <p className="mb-1 text-[10px] font-bold uppercase text-emerald-700">Resolved</p>
                  {diff.resolved.length === 0 ? (
                    <p className="text-[11px] text-slate-400">None</p>
                  ) : (
                    diff.resolved.map((d, i) => (
                      <p key={i} className="text-[11px] text-slate-700">• {d.label}</p>
                    ))
                  )}
                </div>
                <div>
                  <p className="mb-1 text-[10px] font-bold uppercase text-rose-700">New</p>
                  {diff.added.length === 0 ? (
                    <p className="text-[11px] text-slate-400">None</p>
                  ) : (
                    diff.added.map((d, i) => (
                      <p key={i} className="text-[11px] text-slate-700">• {d.label}</p>
                    ))
                  )}
                </div>
                <div>
                  <p className="mb-1 text-[10px] font-bold uppercase text-slate-500">Unchanged</p>
                  {diff.persistent.length === 0 ? (
                    <p className="text-[11px] text-slate-400">None</p>
                  ) : (
                    diff.persistent.map((d, i) => (
                      <p key={i} className="text-[11px] text-slate-700">• {d.label}</p>
                    ))
                  )}
                </div>
              </div>
            )}
          </section>
        );
      })()}

      {/* Section 1: Conflicts / Outdated */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between px-0.5">
          <h3 className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-900">
            <ShieldAlert className="h-4 w-4 text-rose-600" />
            Conflicts / Outdated
          </h3>
          <span className="text-xs font-medium text-slate-500 tabular-nums">{conflicts.length}</span>
        </div>

        {conflicts.length === 0 ? (
          <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs text-slate-500">
            No conflicts or outdated claims detected.
          </div>
        ) : (
          conflicts.map((item, idx) => (
            <article
              key={`${item.claim}-${idx}`}
              className="rounded-xl border border-slate-200 border-l-4 border-l-rose-500 bg-white p-4 shadow-sm"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <p className="text-sm font-semibold text-slate-900">{item.claim}</p>
                <span
                  className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide ${severityClasses(
                    item.severity
                  )}`}
                >
                  {item.severity}
                </span>
              </div>

              <div className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                <div className="rounded-lg border border-rose-100 bg-rose-50/70 p-2.5">
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-rose-700">
                    Input Value
                  </p>
                  <p className="mt-1 text-xs font-medium text-rose-950">{item.input_value}</p>
                </div>
                <div className="rounded-lg border border-emerald-100 bg-emerald-50/70 p-2.5">
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-emerald-700">
                    Official Value
                  </p>
                  <p className="mt-1 text-xs font-medium text-emerald-950">
                    {item.official_value}
                  </p>
                </div>
              </div>

              {item.explanation && (
                <p className="mt-2.5 text-xs leading-relaxed text-slate-600">{item.explanation}</p>
              )}

              <div className="mt-2.5 flex flex-wrap items-center gap-2">
                <span className="text-[11px] font-medium text-slate-400">Source:</span>
                <SourceCitation source={item.source} />
              </div>
            </article>
          ))
        )}
      </section>

      {/* Section 2: Lacking / Missing */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between px-0.5">
          <h3 className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-900">
            <AlertTriangle className="h-4 w-4 text-amber-500" />
            Lacking / Missing
          </h3>
          <span className="text-xs font-medium text-slate-500 tabular-nums">{missing.length}</span>
        </div>

        {missing.length === 0 ? (
          <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs text-slate-500">
            No missing required details flagged.
          </div>
        ) : (
          missing.map((item, idx) => (
            <article
              key={`${item.missing_field}-${idx}`}
              className="rounded-xl border border-slate-200 border-l-4 border-l-amber-400 bg-white p-4 shadow-sm"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <p className="text-sm font-semibold text-slate-900">{item.missing_field}</p>
                <span
                  className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide ${severityClasses(
                    item.severity
                  )}`}
                >
                  {item.severity}
                </span>
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-600">{item.reason}</p>
              {item.recommendation && (
                <p className="mt-2 flex items-start gap-1.5 rounded-lg bg-amber-50/70 px-2.5 py-2 text-[11px] text-amber-900">
                  <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                  <span>{item.recommendation}</span>
                </p>
              )}
            </article>
          ))
        )}
      </section>

      {/* Section 3: Verified */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between px-0.5">
          <h3 className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-900">
            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
            Verified
          </h3>
          <span className="text-xs font-medium text-slate-500 tabular-nums">{verified.length}</span>
        </div>

        {verified.length === 0 ? (
          <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs text-slate-500">
            No claims matched reference docs yet.
          </div>
        ) : (
          verified.map((item, idx) => (
            <article
              key={`${item.claim}-${idx}`}
              className="rounded-xl border border-slate-200 border-l-4 border-l-emerald-500 bg-white p-4 shadow-sm"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <p className="text-sm font-semibold text-slate-900">{item.claim}</p>
                <span className="shrink-0 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 font-mono text-[10px] font-semibold text-emerald-800 tabular-nums">
                  {Math.round((item.confidence ?? 0) * 100)}% conf
                </span>
              </div>
              {item.evidence && (
                <blockquote className="mt-2 border-l-2 border-emerald-200 pl-3 text-xs italic leading-relaxed text-slate-600">
                  “{item.evidence}”
                </blockquote>
              )}
              <div className="mt-2.5 flex flex-wrap items-center gap-2">
                <span className="text-[11px] font-medium text-slate-400">Source:</span>
                <SourceCitation source={item.matched_source} />
              </div>
            </article>
          ))
        )}
      </section>

      {/* Sources & Citations Strip */}
      {sources.length > 0 && (
        <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Sources &amp; Citations ({sources.length})
          </h3>
          <div className="flex flex-wrap gap-2">
            {sources.map((src) => (
              <SourceCitation key={src} source={src} />
            ))}
          </div>
        </section>
      )}

      {/* Collapsible Action Trace Accordion */}
      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <button
          type="button"
          onClick={() => setTraceOpen((open) => !open)}
          aria-expanded={traceOpen}
          className="flex w-full items-center justify-between gap-2 px-4 py-3 text-left transition hover:bg-slate-50"
        >
          <div className="flex items-center gap-2">
            {traceOpen ? (
              <ChevronDown className="h-4 w-4 text-slate-500" />
            ) : (
              <ChevronRight className="h-4 w-4 text-slate-500" />
            )}
            <span className="text-xs font-semibold text-slate-900">Action Trace</span>
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600 tabular-nums">
              {trace.length} steps
            </span>
          </div>
          <span className="text-[11px] text-slate-500">
            {traceOpen ? 'Hide routing log' : 'Inspect Strands Agents routing path'}
          </span>
        </button>

        {traceOpen && (
          <div className="border-t border-slate-100 bg-slate-50/70 p-4">
            {trace.length === 0 ? (
              <p className="text-xs text-slate-500">No trace steps recorded.</p>
            ) : (
              <ol className="space-y-2">
                {trace.map((step, idx) => (
                  <li
                    key={`${step.step}-${idx}`}
                    className="flex items-start gap-3 rounded-lg border border-slate-200 bg-white p-2.5 text-xs"
                  >
                    <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-slate-900 font-mono text-[10px] font-bold text-white tabular-nums">
                      {idx + 1}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase text-slate-700">
                          {step.step}
                        </span>
                        <span className="inline-flex items-center gap-1 font-mono text-[10px] text-slate-400">
                          <Clock className="h-3 w-3" />
                          {formatTime(step.timestamp)}
                        </span>
                      </div>
                      <p className="mt-1 break-words text-xs text-slate-700">{step.detail}</p>
                      {step.url && (
                        <div className="mt-1.5">
                          <SourceCitation source={step.url} />
                        </div>
                      )}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
