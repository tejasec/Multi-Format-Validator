import { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, Info } from 'lucide-react';
import { HeaderBar } from './components/HeaderBar';
import { IngestionPanel } from './components/IngestionPanel';
import { ValidationControls } from './components/ValidationControls';
import { ValidationReportPanel } from './components/ValidationReportPanel';
import { GOLDEN_REFERENCE_FIXTURE, GOLDEN_TARGET_FIXTURE } from './data/fixtures';
import { fetchHealth, ingestDocument, runValidation } from './lib/api';
import type {
  HealthResponse,
  IngestedItem,
  IngestRequest,
  ValidationReport,
} from './types/api';

export function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthStatus, setHealthStatus] = useState<'checking' | 'connected' | 'error'>(
    'checking'
  );
  const [healthError, setHealthError] = useState<string | null>(null);

  const [ingestedItems, setIngestedItems] = useState<IngestedItem[]>([]);
  const [isIngesting, setIsIngesting] = useState(false);
  const [loadingFixtures, setLoadingFixtures] = useState(false);
  const [ingestError, setIngestError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [query, setQuery] = useState('');
  const [allowBrowserAction, setAllowBrowserAction] = useState(false);
  const [targetUrl, setTargetUrl] = useState('');
  const [isRunning, setIsRunning] = useState(false);
  const [loadingStage, setLoadingStage] = useState('');
  const [runError, setRunError] = useState<string | null>(null);
  const [report, setReport] = useState<ValidationReport | null>(null);

  const checkHealth = useCallback(async () => {
    setHealthStatus('checking');
    setHealthError(null);
    try {
      const data = await fetchHealth();
      setHealth(data);
      setHealthStatus('connected');
    } catch (err) {
      setHealth(null);
      setHealthStatus('error');
      setHealthError(err instanceof Error ? err.message : 'Unable to reach /api/health');
    }
  }, []);

  useEffect(() => {
    void checkHealth();
  }, [checkHealth]);

  const showNotice = (msg: string) => {
    setNotice(msg);
    window.setTimeout(() => {
      setNotice((current) => (current === msg ? null : current));
    }, 4500);
  };

  const handleIngest = async (payload: IngestRequest, displayName: string) => {
    setIsIngesting(true);
    setIngestError(null);
    try {
      const res = await ingestDocument(payload);
      const item: IngestedItem = {
        id: `${res.bucket}-${res.filename || displayName}-${Date.now()}`,
        bucket: res.bucket,
        sourceType: res.source_type,
        displayName: res.filename || displayName,
        chunks: res.chunks_extracted ?? res.chunks_indexed ?? 0,
        index: res.opensearch_index,
        timestamp: new Date().toISOString(),
      };
      setIngestedItems((prev) => [
        item,
        ...prev.filter((p) => !(p.bucket === item.bucket && p.displayName === item.displayName)),
      ]);
      if (item.bucket === 'target' && !query.trim()) {
        setQuery(`Validate ${item.displayName} against the Reference Knowledge Base`);
      }
      showNotice(`Indexed "${item.displayName}" (${item.chunks} chunks) into ${item.bucket}`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Ingestion failed.';
      setIngestError(msg);
      throw err;
    } finally {
      setIsIngesting(false);
    }
  };

  const handleLoadFixtures = async () => {
    setLoadingFixtures(true);
    setIngestError(null);
    setRunError(null);
    try {
      await handleIngest(
        {
          bucket: GOLDEN_REFERENCE_FIXTURE.bucket,
          source_type: GOLDEN_REFERENCE_FIXTURE.sourceType,
          filename: GOLDEN_REFERENCE_FIXTURE.filename,
          raw_text: GOLDEN_REFERENCE_FIXTURE.content,
        },
        GOLDEN_REFERENCE_FIXTURE.filename
      );
      await handleIngest(
        {
          bucket: GOLDEN_TARGET_FIXTURE.bucket,
          source_type: GOLDEN_TARGET_FIXTURE.sourceType,
          filename: GOLDEN_TARGET_FIXTURE.filename,
          raw_text: GOLDEN_TARGET_FIXTURE.content,
        },
        GOLDEN_TARGET_FIXTURE.filename
      );
      setQuery(`Validate fixtures/${GOLDEN_TARGET_FIXTURE.filename} against the Reference Knowledge Base`);
      showNotice('Loaded both golden fixtures — click Run Validation to inspect findings.');
    } catch {
      // ingestError already displays actionable backend message
    } finally {
      setLoadingFixtures(false);
    }
  };

  const latestTarget = ingestedItems.find((item) => item.bucket === 'target') || null;

  const handleRunValidation = async () => {
    setRunError(null);
    const effectiveQuery =
      query.trim() ||
      (latestTarget
        ? `Validate ${latestTarget.displayName} against the Reference Knowledge Base`
        : '');

    if (!effectiveQuery) {
      setRunError('Ingest a Target Input or enter text/instruction to validate.');
      return;
    }

    setIsRunning(true);
    setLoadingStage('Extracting claims from Target Input…');
    const stageTimer1 = window.setTimeout(
      () => setLoadingStage('Cross-checking Reference OpenSearch index…'),
      1200
    );
    const stageTimer2 = window.setTimeout(
      () =>
        setLoadingStage(
          allowBrowserAction
            ? 'Checking FireCrawl fallback & dispatching live browser worker…'
            : 'Synthesizing structured validation report…'
        ),
      2800
    );

    try {
      const result = await runValidation({
        query: effectiveQuery,
        allow_browser_action: allowBrowserAction,
        target_url: allowBrowserAction && targetUrl.trim() ? targetUrl.trim() : undefined,
      });
      setReport(result);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : 'Validation request failed.');
    } finally {
      window.clearTimeout(stageTimer1);
      window.clearTimeout(stageTimer2);
      setIsRunning(false);
      setLoadingStage('');
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <HeaderBar
        health={health}
        healthStatus={healthStatus}
        healthError={healthError}
        onRefreshHealth={() => void checkHealth()}
        onLoadFixtures={() => void handleLoadFixtures()}
        loadingFixtures={loadingFixtures}
      />

      {notice && (
        <div className="mx-auto mt-3 max-w-[1440px] px-4 sm:px-6">
          <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs font-medium text-emerald-800 shadow-sm">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
            <span>{notice}</span>
          </div>
        </div>
      )}

      {healthStatus === 'connected' && health && !health.opensearch?.reachable && (
        <div className="mx-auto mt-3 max-w-[1440px] px-4 sm:px-6">
          <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2 text-xs text-amber-900">
            <Info className="h-4 w-4 shrink-0 text-amber-600" />
            <span>
              SAM Local is reachable, but OpenSearch ({health.opensearch_url}) is offline. Start it
              with <code className="rounded bg-amber-100 px-1 py-0.5 font-mono">docker compose up -d</code>.
            </span>
          </div>
        </div>
      )}

      <main className="mx-auto max-w-[1440px] px-4 py-5 sm:px-6">
        <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-12">
          {/* Left Column (~38% -> 5/12 on lg, close to 38-41%) */}
          <div className="space-y-4 lg:col-span-5 xl:col-span-4">
            <IngestionPanel
              ingestedItems={ingestedItems}
              onIngest={handleIngest}
              onClearItems={() => setIngestedItems([])}
              isIngesting={isIngesting || loadingFixtures}
              ingestError={ingestError}
            />
            <ValidationControls
              query={query}
              onQueryChange={setQuery}
              allowBrowserAction={allowBrowserAction}
              onAllowBrowserActionChange={setAllowBrowserAction}
              targetUrl={targetUrl}
              onTargetUrlChange={setTargetUrl}
              onRunValidation={() => void handleRunValidation()}
              isRunning={isRunning}
              loadingStage={loadingStage}
              runError={runError}
              latestTargetName={latestTarget?.displayName || null}
            />
          </div>

          {/* Right Column (~62% -> 7/12 on lg, 8/12 on xl) */}
          <div className="lg:col-span-7 xl:col-span-8">
            <ValidationReportPanel
              report={report}
              isRunning={isRunning}
              loadingStage={loadingStage}
            />
          </div>
        </div>
      </main>
    </div>
  );
}

export default App;
