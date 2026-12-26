export type AnalysisScope = 'hld' | 'lld';

export interface AnalysisNodeMetrics {
  id: string;
  label: string;
  ca: number;
  ce: number;
  instability: number;
  blast_radius: number;
  blast_nodes: string[];
}

export interface AnalysisHotspot {
  id: string;
  label: string;
  ca: number;
  ce: number;
  instability: number;
  blast_radius: number;
}

export interface AnalysisResponse {
  scope: AnalysisScope;
  cycles: string[][];
  nodes: Record<string, AnalysisNodeMetrics>;
  hotspots: AnalysisHotspot[];
}

export interface PathResponse {
  found: boolean;
  scope: AnalysisScope;
  path: string[];
  hops: number;
  edges: string[];
}

export interface RuleCheckResult {
  id: string;
  label: string;
  passed: boolean;
  detail: string;
  offending_nodes: string[];
  offending_edges: string[];
}

export interface RulesResponse {
  passed: boolean;
  config_found: boolean;
  exit_code: number;
  checks: RuleCheckResult[];
}

export interface DiffEdgeSummary {
  source: string;
  target: string;
  label: string;
}

export interface DiffBlastDelta {
  id: string;
  label: string;
  before: number;
  after: number;
  delta: number;
}

export interface DiffResponse {
  scope: AnalysisScope;
  ref_a?: string;
  ref_b?: string;
  added_nodes: string[];
  removed_nodes: string[];
  added_edges: DiffEdgeSummary[];
  removed_edges: DiffEdgeSummary[];
  new_cycles: string[][];
  resolved_cycles: string[][];
  blast_deltas: DiffBlastDelta[];
  markdown: string;
  partial?: boolean;
}

export interface DiffOverlay {
  addedEdges: { source: string; target: string }[];
  addedNodes: string[];
  cycleNodes: string[];
}

export type RefactorTarget =
  | { kind: 'container'; id: string }
  | { kind: 'file'; id: string }
  | { kind: 'cycle'; nodes: string[]; scope: AnalysisScope };
