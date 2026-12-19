import { Clock, Database, History, X } from 'lucide-react';
import type { ReportHistoryItem } from '../types/api';

interface HistoryDrawerProps {
  open: boolean;
  onClose: () => void;
  items: ReportHistoryItem[];
  dynamoEnabled: boolean;
  dynamoReason?: string;
  onLoadReport: (item: ReportHistoryItem) => void;
  onCompareReport: (item: ReportHistoryItem) => void;
}

function fmtTimestamp(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toISOString().replace('T', ' ').slice(0, 19) + 'Z';
}

export function HistoryDrawer({
  open,
  onClose,
  items,
  dynamoEnabled,
  dynamoReason,
  onLoadReport,
  onCompareReport,
}: HistoryDrawerProps) {
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/30 backdrop-blur-[1px]">
      <div className="flex h-full w-full max-w-md flex-col border-l border-slate-200 bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-slate-700" />
            <h2 className="text-sm font-semibold text-slate-900">Validation History</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close history"
            className="rounded-md p-1 text-slate-500 transition hover:bg-slate-100 hover:text-slate-800"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="border-b border-slate-100 bg-slate-50 px-4 py-2 text-[11px] text-slate-600">
          <div className="flex items-center gap-1.5">
            <Database className="h-3.5 w-3.5 text-slate-500" />
            {dynamoEnabled ? (
              <span className="font-medium text-emerald-700">
                LocalStack DynamoDB connected — history persists across restarts.
              </span>
            ) : (
              <span>
                Session history active (LocalStack DynamoDB off
                {dynamoReason ? `: ${dynamoReason.slice(0, 60)}` : ''}).
              </span>
            )}
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-4">
          {items.length === 0 ? (
            <p className="rounded-lg border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
              No past validation runs yet. Click <strong>Run Validation</strong> to record your
              first report.
            </p>
          ) : (
            <ul className="space-y-2.5">
              {items.map((item) => (
                <li
                  key={item.report_id}
                  className="rounded-lg border border-slate-200 bg-white p-3 shadow-xs"
                >
                  <div className="flex items-start justify-between gap-2">
                    <p className="truncate text-xs font-semibold text-slate-900">
                      {item.target || 'Inline query'}
                    </p>
                    <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
                      {item.route_taken}
                    </span>
                  </div>
                  <p className="mt-1 inline-flex items-center gap-1 font-mono text-[10px] text-slate-400">
                    <Clock className="h-3 w-3" />
                    {fmtTimestamp(item.created_at)}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-1.5 text-[10px] font-semibold tabular-nums">
                    <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-emerald-700">
                      {item.verified_count} Verified
                    </span>
                    <span className="rounded-full bg-rose-50 px-2 py-0.5 text-rose-700">
                      {item.conflicts_count} Conflicts
                    </span>
                    <span className="rounded-full bg-amber-50 px-2 py-0.5 text-amber-800">
                      {item.missing_count} Missing
                    </span>
                  </div>
                  {item.report && (
                    <div className="mt-2.5 flex gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          onLoadReport(item);
                          onClose();
                        }}
                        className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 transition hover:bg-slate-50"
                      >
                        View
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          onCompareReport(item);
                          onClose();
                        }}
                        className="rounded-md border border-indigo-200 bg-indigo-50 px-2 py-1 text-[11px] font-medium text-indigo-700 transition hover:bg-indigo-100"
                      >
                        Use as Diff Baseline
                      </button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
