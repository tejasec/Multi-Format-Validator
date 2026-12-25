import { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, Info } from 'lucide-react';
import { HeaderBar } from './components/HeaderBar';
import { HistoryDrawer } from './components/HistoryDrawer';
import { IngestionPanel } from './components/IngestionPanel';
import { ValidationControls } from './components/ValidationControls';
import { ValidationReportPanel } from './components/ValidationReportPanel';
import { GOLDEN_REFERENCE_FIXTURE, GOLDEN_TARGET_FIXTURE } from './data/fixtures';
import { fetchDocuments, fetchHealth, fetchReports, ingestDocument, runValidation } from './lib/api';
import type {
  HealthResponse,
  IngestedItem,
  IngestRequest,
  LlmProvider,
  ReportHistoryItem,
  ValidationDomain,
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
  const [domain, setDomain] = useState<ValidationDomain>('auto');
  const [llmProvider, setLlmProvider] = useState<LlmProvider>('deterministic');
  const [ollamaModel, setOllamaModel] = useState('qwen3:4b');
  const [selectedTargetName, setSelectedTargetName] = useState<string | null>(null);
  const [allowBrowserAction, setAllowBrowserAction] = useState(false);
  const [targetUrl, setTargetUrl] = useState('');
  const [isRunning, setIsRunning] = useState(false);
  const [loadingStage, setLoadingStage] = useState('');
  const [runError, setRunError] = useState<string | null>(null);
  const [report, setReport] = useState<ValidationReport | null>(null);
  const [previousReport, setPreviousReport] = useState<ValidationReport | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyItems, setHistoryItems] = useState<ReportHistoryItem[]>([]);
  const [dynamoEnabled, setDynamoEnabled] = useState(false);
  const [dynamoReason, setDynamoReason] = useState<string | undefined>(undefined);

  const hydrateReports = useCallback(async () => {
    try {
      const data = await fetchReports(25);
      setDynamoEnabled(Boolean(data.enabled));
      setDynamoReason(data.reason);
      if (Array.isArray(data.reports) && data.reports.length > 0) {
        setHistoryItems(data.reports);
      }
    } catch {
      setDynamoEnabled(false);
    }
  }, []);

  const hydrateDocuments = useCallback(async () => {
    try {
      const docs = await fetchDocuments();
      const refList: IngestedItem[] = (docs.reference || []).map((d) => ({
        id: `reference-${d.filename}`,
        bucket: 'reference',
        sourceType: d.source_type,
        displayName: d.filename,
        chunks: d.chunk_count,
        index: d.index,
        timestamp: d.indexed_at,
      }));
      const tgtList: IngestedItem[] = (docs.target || []).map((d) => ({
        id: `target-${d.filename}`,
        bucket: 'target',
        sourceType: d.source_type,
        displayName: d.filename,
        chunks: d.chunk_count,
        index: d.index,
        timestamp: d.indexed_at,
      }));
      const combined = [...refList, ...tgtList];
      if (combined.length > 0) {
        setIngestedItems(combined);
        if (tgtList.length > 0) {
          setSelectedTargetName((prev) => prev || tgtList[0].displayName);
          setQuery((prev) =>
            prev.trim()
              ? prev
              : `Validate ${tgtList[0].displayName} against the Reference Knowledge Base`
          );
        }
      }
    } catch {
      // Non-fatal: sidebar simply starts empty if /api/documents is unavailable
    }
  }, []);

  const checkHealth = useCallback(async () => {
    setHealthStatus('checking');
    setHealthError(null);
    try {
      const data = await fetchHealth();
      setHealth(data);
      setHealthStatus('connected');
      if (data.opensearch?.reachable) {
        void hydrateDocuments();
      }
      void hydrateReports();
    } catch (err) {
      setHealth(null);
      setHealthStatus('error');
      setHealthError(err instanceof Error ? err.message : 'Unable to reach /api/health');
    }
  }, [hydrateDocuments, hydrateReports]);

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
      if (item.bucket === 'target') {
        setSelectedTargetName(item.displayName);
        if (!query.trim()) {
          setQuery(`Validate ${item.displayName} against the Reference Knowledge Base`);
        }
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
    if (loadingFixtures || isIngesting) return;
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
        target_doc_id:
          selectedTargetName && !effectiveQuery.includes(selectedTargetName)
            ? undefined
            : selectedTargetName || undefined,
        domain,
        llm_provider: llmProvider,
        ollama_model: llmProvider === 'ollama' ? ollamaModel : undefined,
      });
      if (report) {
        setPreviousReport(report);
      }
      setReport(result);
      const entry: ReportHistoryItem = {
        report_id: result.report_id || `session-${Date.now()}`,
        created_at: result.created_at || new Date().toISOString(),
        target: result.target || effectiveQuery,
        query: effectiveQuery,
        route_taken: result.route_taken,
        llm_provider_used: result.llm_provider_used,
        verified_count: result.verified.length,
        conflicts_count: result.conflicts_or_outdated.length,
        missing_count: result.lacking_or_missing.length,
        report: result,
      };
      setHistoryItems((prev) => [entry, ...prev.filter((p) => p.report_id !== entry.report_id)]);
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
        onOpenHistory={() => {
          void hydrateReports();
          setHistoryOpen(true);
        }}
        historyCount={historyItems.length}
      />

      <HistoryDrawer
        open={historyOpen}
        onClose={() => setHistoryOpen(false)}
        items={historyItems}
        dynamoEnabled={dynamoEnabled}
        dynamoReason={dynamoReason}
        onLoadReport={(item) => {
          if (item.report) {
            if (report && report.report_id !== item.report.report_id) {
              setPreviousReport(report);
            }
            setReport(item.report);
          }
        }}
        onCompareReport={(item) => {
          if (item.report) {
            setPreviousReport(item.report);
            showNotice(`Diff baseline set to "${item.target}"`);
          }
        }}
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
              selectedTargetName={selectedTargetName}
              onSelectTarget={(filename) => {
                setSelectedTargetName(filename);
                setQuery(`Validate ${filename} against the Reference Knowledge Base`);
              }}
              onIngest={handleIngest}
              onClearItems={() => {
                setIngestedItems([]);
                setSelectedTargetName(null);
              }}
              isIngesting={isIngesting || loadingFixtures}
              ingestError={ingestError}
            />
            <ValidationControls
              query={query}
              onQueryChange={setQuery}
              domain={domain}
              onDomainChange={setDomain}
              llmProvider={llmProvider}
              ollamaModel={ollamaModel}
              onLlmChoiceChange={(prov, model) => {
                setLlmProvider(prov);
                setOllamaModel(model);
              }}
              allowBrowserAction={allowBrowserAction}
              onAllowBrowserActionChange={setAllowBrowserAction}
              workerReachable={health?.stagehand_worker?.reachable}
              targetUrl={targetUrl}
              onTargetUrlChange={setTargetUrl}
              onRunValidation={() => void handleRunValidation()}
              isRunning={isRunning}
              loadingStage={loadingStage}
              runError={runError}
              latestTargetName={selectedTargetName || latestTarget?.displayName || null}
            />
          </div>

          {/* Right Column (~62% -> 7/12 on lg, 8/12 on xl) */}
          <div className="lg:col-span-7 xl:col-span-8">
            <ValidationReportPanel
              report={report}
              previousReport={previousReport}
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
