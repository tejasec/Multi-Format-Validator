import type {
  DocumentsResponse,
  HealthResponse,
  IngestRequest,
  IngestResponse,
  ReportsResponse,
  RunRequest,
  SourceType,
  ValidationReport,
} from '../types/api';

const API_BASE = '/api';

async function readErrorMessage(response: Response): Promise<string> {
  const contentType = response.headers.get('content-type') || '';
  try {
    if (contentType.includes('application/json')) {
      const data = (await response.json()) as { error?: string; message?: string };
      return data.error || data.message || `Request failed with HTTP ${response.status}`;
    }
    const text = (await response.text()).trim();
    return text ? text.slice(0, 240) : `Request failed with HTTP ${response.status}`;
  } catch {
    return `Request failed with HTTP ${response.status}`;
  }
}

export async function fetchHealth(): Promise<HealthResponse> {
  const response = await fetch(`${API_BASE}/health`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  if (!response.ok) {
    throw new Error(await readErrorMessage(response));
  }
  return (await response.json()) as HealthResponse;
}

export async function fetchDocuments(): Promise<DocumentsResponse> {
  const response = await fetch(`${API_BASE}/documents`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  if (!response.ok) {
    throw new Error(await readErrorMessage(response));
  }
  return (await response.json()) as DocumentsResponse;
}

export async function ingestDocument(payload: IngestRequest): Promise<IngestResponse> {
  const response = await fetch(`${API_BASE}/ingest`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw new Error(await readErrorMessage(response));
  }
  return (await response.json()) as IngestResponse;
}

export async function fetchReports(limit = 20): Promise<ReportsResponse> {
  const response = await fetch(`${API_BASE}/reports?limit=${encodeURIComponent(String(limit))}`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  if (!response.ok) {
    throw new Error(await readErrorMessage(response));
  }
  return (await response.json()) as ReportsResponse;
}

export async function runValidation(payload: RunRequest): Promise<ValidationReport> {
  const response = await fetch(`${API_BASE}/run`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw new Error(await readErrorMessage(response));
  }
  const raw = (await response.json()) as Partial<ValidationReport>;
  return {
    report_id: raw.report_id,
    created_at: raw.created_at,
    query: raw.query,
    target: raw.target,
    domain: raw.domain,
    llm_provider_used: raw.llm_provider_used,
    persisted: raw.persisted,
    route_taken: raw.route_taken || 'Local Docs',
    verified: Array.isArray(raw.verified) ? raw.verified : [],
    conflicts_or_outdated: Array.isArray(raw.conflicts_or_outdated)
      ? raw.conflicts_or_outdated
      : [],
    lacking_or_missing: Array.isArray(raw.lacking_or_missing)
      ? raw.lacking_or_missing
      : [],
    sources: Array.isArray(raw.sources) ? raw.sources : [],
    action_trace: Array.isArray(raw.action_trace) ? raw.action_trace : [],
  };
}

export function detectSourceType(filename: string): SourceType | null {
  const ext = filename.split('.').pop()?.toLowerCase() || '';
  switch (ext) {
    case 'pdf':
      return 'pdf';
    case 'docx':
      return 'docx';
    case 'md':
    case 'markdown':
      return 'markdown';
    case 'txt':
      return 'text';
    case 'csv':
      return 'csv';
    case 'json':
      return 'json';
    default:
      return null;
  }
}

export function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = typeof reader.result === 'string' ? reader.result : '';
      const commaIdx = result.indexOf(',');
      resolve(commaIdx >= 0 ? result.slice(commaIdx + 1) : result);
    };
    reader.onerror = () => reject(new Error(`Failed to read file "${file.name}"`));
    reader.readAsDataURL(file);
  });
}

export function isHttpUrl(value: string): boolean {
  return /^https?:\/\//i.test(value.trim());
}
