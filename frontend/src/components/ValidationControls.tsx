import { AlertCircle, Globe, Loader2, Play } from 'lucide-react';
import type { LlmProvider, ValidationDomain } from '../types/api';

interface ValidationControlsProps {
  query: string;
  onQueryChange: (value: string) => void;
  domain: ValidationDomain;
  onDomainChange: (value: ValidationDomain) => void;
  llmProvider: LlmProvider;
  ollamaModel: string;
  onLlmChoiceChange: (provider: LlmProvider, ollamaModel: string) => void;
  allowBrowserAction: boolean;
  onAllowBrowserActionChange: (value: boolean) => void;
  workerReachable: boolean | undefined;
  targetUrl: string;
  onTargetUrlChange: (value: string) => void;
  onRunValidation: () => void;
  isRunning: boolean;
  loadingStage: string;
  runError: string | null;
  latestTargetName: string | null;
}

export function ValidationControls({
  query,
  onQueryChange,
  domain,
  onDomainChange,
  llmProvider,
  ollamaModel,
  onLlmChoiceChange,
  allowBrowserAction,
  onAllowBrowserActionChange,
  workerReachable,
  targetUrl,
  onTargetUrlChange,
  onRunValidation,
  isRunning,
  loadingStage,
  runError,
  latestTargetName,
}: ValidationControlsProps) {
  const llmSelectValue = llmProvider === 'ollama' ? `ollama:${ollamaModel}` : llmProvider;
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="mb-3">
        <h2 className="text-sm font-semibold text-slate-900">2. Run Validation</h2>
        <p className="text-xs text-slate-500">
          {latestTargetName ? (
            <>
              Target ready:{' '}
              <span className="font-mono font-medium text-indigo-700">{latestTargetName}</span>
            </>
          ) : (
            <>
              Cross-checks via{' '}
              <code className="rounded bg-slate-100 px-1 py-0.5 font-mono text-[11px] text-slate-700">
                POST /api/run
              </code>
            </>
          )}
        </p>
      </div>

      <div className="space-y-3.5">
        <div>
          <label
            htmlFor="validation-query"
            className="mb-1 block text-[11px] font-semibold uppercase tracking-wider text-slate-500"
          >
            Validation Instruction / Inline Text
          </label>
          <input
            id="validation-query"
            type="text"
            value={query}
            onChange={(e) => onQueryChange(e.target.value)}
            placeholder="Validate target_draft.md against the Reference Knowledge Base"
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
          />
        </div>

        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          <div>
            <label
              htmlFor="validation-domain"
              className="mb-1 block text-[11px] font-semibold uppercase tracking-wider text-slate-500"
            >
              Validation Focus
            </label>
            <select
              id="validation-domain"
              value={domain}
              onChange={(e) => onDomainChange(e.target.value as ValidationDomain)}
              className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
            >
              <option value="auto">Auto-detect</option>
              <option value="event">Event Brief</option>
              <option value="schedule">Schedule / Agenda</option>
              <option value="policy">Policy / Compliance</option>
              <option value="general">General Fact-Check</option>
            </select>
          </div>
          <div>
            <label
              htmlFor="llm-provider"
              className="mb-1 block text-[11px] font-semibold uppercase tracking-wider text-slate-500"
            >
              LLM Provider
            </label>
            <select
              id="llm-provider"
              value={llmSelectValue}
              onChange={(e) => {
                const v = e.target.value;
                if (v.startsWith('ollama:')) {
                  onLlmChoiceChange('ollama', v.slice('ollama:'.length));
                } else {
                  onLlmChoiceChange(v as LlmProvider, ollamaModel);
                }
              }}
              className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
            >
              <option value="auto">Auto (Cloud API → Ollama)</option>
              <option value="ollama:qwen3:4b">Ollama (qwen3:4b)</option>
              <option value="ollama:gemma4:12b">Ollama (gemma4:12b)</option>
              <option value="openai">Cloud API (configured)</option>
              <option value="deterministic">Deterministic only</option>
            </select>
          </div>
        </div>

        {/* Allow Live Browser Action Toggle */}
        <div className="rounded-lg border border-slate-200 bg-slate-50/80 p-3">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <label
                htmlFor="browser-action-toggle"
                className="flex cursor-pointer items-center gap-1.5 text-xs font-semibold text-slate-900"
              >
                <Globe className="h-3.5 w-3.5 text-teal-600" />
                Allow Live Browser Action
              </label>
              <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                Dispatches CrewAI + Stagehand + Playwright to verify dynamic registration/event
                pages.
              </p>
            </div>
            <button
              id="browser-action-toggle"
              type="button"
              role="switch"
              aria-checked={allowBrowserAction}
              onClick={() => onAllowBrowserActionChange(!allowBrowserAction)}
              className={`relative mt-0.5 inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full transition ${
                allowBrowserAction ? 'bg-teal-600' : 'bg-slate-300'
              }`}
            >
              <span
                className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow transition ${
                  allowBrowserAction ? 'translate-x-4.5' : 'translate-x-1'
                }`}
              />
            </button>
          </div>

          {allowBrowserAction && (
            <div className="mt-2.5 border-t border-slate-200 pt-2.5">
              <label
                htmlFor="target-url-input"
                className="mb-1 block text-[11px] font-medium text-slate-600"
              >
                Dynamic Event / Registration URL (optional)
              </label>
              <input
                id="target-url-input"
                type="url"
                value={targetUrl}
                onChange={(e) => onTargetUrlChange(e.target.value)}
                placeholder="https://example.com/register"
                className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600"
              />
              {workerReachable === false && (
                <p className="mt-1.5 text-[11px] text-amber-800">
                  Browser worker (<code className="font-mono">:8001</code>) looks unreachable from
                  SAM Local — start it via <code className="font-mono">./scripts/start_dev.sh</code>.
                </p>
              )}
            </div>
          )}
        </div>

        {runError && (
          <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600" />
            <span className="break-words">{runError}</span>
          </div>
        )}

        <button
          type="button"
          onClick={onRunValidation}
          disabled={isRunning}
          className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-70"
        >
          {isRunning ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              <span>{loadingStage || 'Validating…'}</span>
            </>
          ) : (
            <>
              <Play className="h-4 w-4 fill-current" />
              <span>Run Validation</span>
            </>
          )}
        </button>
      </div>
    </section>
  );
}
