import {
  CheckCircle2,
  History,
  Loader2,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  XCircle,
} from 'lucide-react';
import type { HealthResponse } from '../types/api';

interface HeaderBarProps {
  health: HealthResponse | null;
  healthStatus: 'checking' | 'connected' | 'error';
  healthError: string | null;
  onRefreshHealth: () => void;
  onLoadFixtures: () => void;
  loadingFixtures: boolean;
  onOpenHistory: () => void;
  historyCount: number;
}

export function HeaderBar({
  health,
  healthStatus,
  healthError,
  onRefreshHealth,
  onLoadFixtures,
  loadingFixtures,
  onOpenHistory,
  historyCount,
}: HeaderBarProps) {
  const osUp = health?.opensearch?.reachable;
  const ollamaUp = health?.ollama?.reachable;
  const workerUp = health?.stagehand_worker?.reachable;

  const statusTooltip =
    healthStatus === 'connected'
      ? `OpenSearch: ${osUp ? 'up' : 'down'} · Ollama: ${ollamaUp ? 'up' : 'down'} · Browser worker: ${workerUp ? 'up' : 'down'}`
      : healthError || 'Click to retry /api/health';

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
      <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-slate-900 text-white shadow-sm">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <h1 className="truncate text-base font-semibold tracking-tight text-slate-900 sm:text-lg">
              Multi-Format Input Validator &amp; Gap/Fact-Checker
            </h1>
            <p className="truncate text-xs text-slate-500">
              AWS SAM Local · Strands Agents · OpenSearch · FireCrawl · Stagehand
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {healthStatus === 'checking' && (
            <button
              type="button"
              onClick={onRefreshHealth}
              className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-600 transition hover:bg-slate-100"
            >
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Checking backend…
            </button>
          )}

          {healthStatus === 'connected' && (
            <button
              type="button"
              onClick={onRefreshHealth}
              title={statusTooltip}
              className="inline-flex items-center gap-2 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-medium text-emerald-800 transition hover:bg-emerald-100"
            >
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
              <span>AWS SAM Local: Connected</span>
              {osUp !== undefined && (
                <span
                  className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${
                    osUp
                      ? 'bg-emerald-200/70 text-emerald-900'
                      : 'bg-amber-200/80 text-amber-900'
                  }`}
                >
                  OS {osUp ? 'ON' : 'OFF'}
                </span>
              )}
            </button>
          )}

          {healthStatus === 'error' && (
            <button
              type="button"
              onClick={onRefreshHealth}
              title={statusTooltip}
              className="inline-flex items-center gap-1.5 rounded-full border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-medium text-rose-800 transition hover:bg-rose-100"
            >
              <XCircle className="h-3.5 w-3.5 text-rose-600" />
              <span>Backend Offline</span>
              <span className="inline-flex items-center gap-1 border-l border-rose-200 pl-1.5 font-semibold">
                <RefreshCw className="h-3 w-3" />
                Retry
              </span>
            </button>
          )}

          <button
            type="button"
            onClick={onOpenHistory}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50"
          >
            <History className="h-3.5 w-3.5 text-slate-500" />
            <span>History</span>
            {historyCount > 0 && (
              <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] font-bold text-slate-700 tabular-nums">
                {historyCount}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={onLoadFixtures}
            disabled={loadingFixtures}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-100 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {loadingFixtures ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" />
            )}
            <span>{loadingFixtures ? 'Loading Fixtures…' : 'Load Golden Fixtures'}</span>
          </button>
        </div>
      </div>
    </header>
  );
}
