export type Bucket = 'reference' | 'target';

export type SourceType =
  | 'pdf'
  | 'text'
  | 'markdown'
  | 'docx'
  | 'csv'
  | 'json'
  | 'url';

export type Severity = 'high' | 'medium' | 'low';

export type ValidationDomain = 'auto' | 'event' | 'schedule' | 'policy' | 'general';

export type LlmProvider = 'auto' | 'openai' | 'ollama' | 'deterministic';

export interface DocumentSummary {
  bucket: Bucket;
  filename: string;
  source_type: SourceType;
  source_url?: string;
  chunk_count: number;
  index: string;
  indexed_at: string;
}

export interface DocumentsResponse {
  reference?: DocumentSummary[];
  target?: DocumentSummary[];
}

export interface ServiceProbe {
  reachable: boolean;
  url: string;
  status_code?: number;
  status?: string;
  version?: string;
  cluster_name?: string;
  error?: string;
}

export interface HealthResponse {
  status: string;
  service: string;
  opensearch_url?: string;
  opensearch?: ServiceProbe;
  ollama_base_url?: string;
  ollama?: ServiceProbe;
  stagehand_worker_url?: string;
  stagehand_worker?: ServiceProbe;
  embedding_model?: string;
  firecrawl_configured?: boolean;
  llm_configured?: boolean;
}

export interface IngestRequest {
  bucket: Bucket;
  source_type: SourceType;
  filename?: string;
  file_base64?: string;
  raw_text?: string;
  url?: string;
}

export interface IngestResponse {
  status: string;
  bucket: Bucket;
  source_type: SourceType;
  filename?: string;
  chunks_extracted: number;
  chunks_indexed?: number;
  embedding_model?: string;
  embedding_dim?: number;
  opensearch_index: string;
  opensearch_target?: string;
  doc_ids?: string[];
}

export interface IngestedItem {
  id: string;
  bucket: Bucket;
  sourceType: SourceType;
  displayName: string;
  chunks: number;
  index: string;
  timestamp: string;
}

export interface RunRequest {
  query: string;
  allow_browser_action: boolean;
  target_url?: string;
  target_doc_id?: string;
  domain?: ValidationDomain;
  llm_provider?: LlmProvider;
  ollama_model?: string;
}

export interface PersistedMeta {
  stored: boolean;
  report_id?: string;
  table?: string;
  reason?: string;
}

export interface ReportHistoryItem {
  report_id: string;
  created_at: string;
  target: string;
  query: string;
  route_taken: string;
  llm_provider_used?: string;
  verified_count: number;
  conflicts_count: number;
  missing_count: number;
  report: ValidationReport | null;
}

export interface ReportsResponse {
  enabled: boolean;
  reports: ReportHistoryItem[];
  reason?: string;
}

export interface VerifiedItem {
  claim: string;
  matched_source: string;
  evidence: string;
  confidence: number;
}

export interface ConflictItem {
  claim: string;
  input_value: string;
  official_value: string;
  source: string;
  severity: Severity;
  explanation?: string;
}

export interface MissingItem {
  missing_field: string;
  reason: string;
  severity: Severity;
  recommendation?: string;
}

export interface ActionTraceStep {
  step: string;
  url: string | null;
  detail: string;
  timestamp: string;
}

export interface ValidationReport {
  report_id?: string;
  created_at?: string;
  query?: string;
  target?: string;
  domain?: string;
  llm_provider_used?: string;
  persisted?: PersistedMeta;
  route_taken: string;
  verified: VerifiedItem[];
  conflicts_or_outdated: ConflictItem[];
  lacking_or_missing: MissingItem[];
  sources: string[];
  action_trace: ActionTraceStep[];
}
