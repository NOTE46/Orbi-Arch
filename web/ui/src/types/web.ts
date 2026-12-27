import type { AnalysisResponse, RuleCheckResult } from '@shared/types/analysis';
import type { RenderSession } from '@shared/types/schema';

export type RulesStatus = 'passed' | 'incomplete' | 'failed';

export interface WebRulesReport {
  passed: boolean;
  config_found: boolean;
  exit_code: number;
  scope: 'hld' | 'lld';
  partial: boolean;
  status: RulesStatus;
  error?: string;
  checks: RuleCheckResult[];
}

export interface WebScanMeta {
  total_code_files: number;
  files_scanned: number;
  truncated: boolean;
  skipped_count: number;
  missing_packs: string[];
  unpacked_files: number;
  unpacked_bytes: number;
  full_commit_sha: string;
  supported_languages: string[];
  detected_unsupported_exts: string[];
}

export interface WebScanPayload {
  session: RenderSession;
  analysis: {
    hld: AnalysisResponse;
    lld: AnalysisResponse;
  };
  rules_report: WebRulesReport | null;
  scan_meta: WebScanMeta;
}

export interface DemoManifestEntry {
  slug: string;
  name: string;
  repo: string;
  description: string;
  commit_sha: string;
  full_commit_sha?: string;
  files_scanned: number;
  total_code_files: number;
  truncated: boolean;
}

export interface DemoManifest {
  demos: DemoManifestEntry[];
}
