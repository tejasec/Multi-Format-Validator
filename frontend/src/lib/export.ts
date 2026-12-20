import type { Severity, ValidationReport } from '../types/api';

export interface DiffItem {
  kind: 'conflict' | 'missing';
  label: string;
  severity: Severity;
}

export interface ReportDiff {
  resolved: DiffItem[];
  added: DiffItem[];
  persistent: DiffItem[];
}

function severityToSarifLevel(severity: Severity): 'error' | 'warning' | 'note' {
  if (severity === 'high') return 'error';
  if (severity === 'medium') return 'warning';
  return 'note';
}

export function buildMarkdownReport(r: ValidationReport): string {
  const lines: string[] = [
    `# Validation Report — ${r.target || 'Input'}`,
    `- **Route Taken:** ${r.route_taken}`,
    ...(r.llm_provider_used ? [`- **LLM Provider:** ${r.llm_provider_used}`] : []),
    `- **Summary:** ${r.verified.length} verified · ${r.conflicts_or_outdated.length} conflicts · ${r.lacking_or_missing.length} missing`,
    '',
  ];
  if (r.conflicts_or_outdated.length) {
    lines.push('## Conflicts / Outdated');
    for (const c of r.conflicts_or_outdated) {
      lines.push(
        `- **[${c.severity.toUpperCase()}]** ${c.claim} — Input: \`${c.input_value}\` vs Official: \`${c.official_value}\` (${c.source})`
      );
    }
    lines.push('');
  }
  if (r.lacking_or_missing.length) {
    lines.push('## Lacking / Missing');
    for (const m of r.lacking_or_missing) {
      lines.push(`- **[${m.severity.toUpperCase()}]** ${m.missing_field} — ${m.reason}`);
    }
    lines.push('');
  }
  if (r.verified.length) {
    lines.push('## Verified');
    for (const v of r.verified) {
      lines.push(
        `- ${v.claim} (${Math.round(v.confidence * 100)}% conf, source: ${v.matched_source})`
      );
    }
    lines.push('');
  }
  return lines.join('\n');
}

export function buildSarifReport(r: ValidationReport): Record<string, unknown> {
  const uri = r.target || 'input-draft';
  const results = [
    ...r.conflicts_or_outdated.map((c) => ({
      ruleId: 'multi-format-validator/conflict-or-outdated',
      level: severityToSarifLevel(c.severity),
      message: {
        text: `${c.claim} (Input: "${c.input_value}" vs Official: "${c.official_value}", Source: ${c.source})`,
      },
      locations: [{ physicalLocation: { artifactLocation: { uri } } }],
      properties: { severity: c.severity, source: c.source },
    })),
    ...r.lacking_or_missing.map((m) => ({
      ruleId: 'multi-format-validator/lacking-or-missing',
      level: severityToSarifLevel(m.severity),
      message: { text: `Missing "${m.missing_field}": ${m.reason}` },
      locations: [{ physicalLocation: { artifactLocation: { uri } } }],
      properties: { severity: m.severity, recommendation: m.recommendation || '' },
    })),
  ];

  return {
    $schema: 'https://json.schemastore.org/sarif-2.1.0.json',
    version: '2.1.0',
    runs: [
      {
        tool: {
          driver: {
            name: 'Multi-Format Validator',
            informationUri: 'https://github.com/tejasec/Multi-Format-Validator',
            rules: [
              {
                id: 'multi-format-validator/conflict-or-outdated',
                shortDescription: { text: 'Input claim conflicts with or is outdated vs reference.' },
              },
              {
                id: 'multi-format-validator/lacking-or-missing',
                shortDescription: { text: 'Required detail missing from input.' },
              },
            ],
          },
        },
        results,
      },
    ],
  };
}

function toIssueMap(r: ValidationReport): Map<string, DiffItem> {
  const map = new Map<string, DiffItem>();
  for (const c of r.conflicts_or_outdated || []) {
    const key = `conflict:${c.claim.toLowerCase().trim()}`;
    map.set(key, { kind: 'conflict', label: c.claim, severity: c.severity });
  }
  for (const m of r.lacking_or_missing || []) {
    const key = `missing:${m.missing_field.toLowerCase().trim()}`;
    map.set(key, { kind: 'missing', label: m.missing_field, severity: m.severity });
  }
  return map;
}

export function computeReportDiff(prev: ValidationReport, curr: ValidationReport): ReportDiff {
  const prevMap = toIssueMap(prev);
  const currMap = toIssueMap(curr);
  const resolved: DiffItem[] = [];
  const added: DiffItem[] = [];
  const persistent: DiffItem[] = [];

  for (const [key, item] of prevMap.entries()) {
    if (currMap.has(key)) {
      persistent.push(currMap.get(key)!);
    } else {
      resolved.push(item);
    }
  }
  for (const [key, item] of currMap.entries()) {
    if (!prevMap.has(key)) {
      added.push(item);
    }
  }
  return { resolved, added, persistent };
}
