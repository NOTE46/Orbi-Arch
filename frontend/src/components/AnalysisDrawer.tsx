import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity, AlertTriangle, Check, Copy, GitCompareArrows, Loader2, RefreshCw, Route, ShieldCheck, X,
} from 'lucide-react';
import { diffSessionRefs, evaluateSessionRules, fetchAnalysis, fetchShortestPath } from '../lib/api';
import type {
  AnalysisResponse, AnalysisScope, DiffOverlay, DiffResponse, PathResponse, RefactorTarget, RulesResponse,
} from '../types/analysis';
import type { RenderSession } from '../types/schema';

export type DrawerTab = 'analysis' | 'rules' | 'diff';

const SAMPLE_ORBIARCH_TOML = `[rules]
max_cycles = 0
max_fan_out = 8

[[rules.forbid]]
from = "frontend"
to = "data"
reason = "Frontend must go through API"`;

export interface AnalysisDrawerProps {
  session: RenderSession;
  activeContainerId: string | null;
  backendOnline: boolean;
  hasActiveHighlight: boolean;
  diffOverlayActive: boolean;
  onHighlight: (nodes: string[], edges: string[], scope?: AnalysisScope) => void;
  onSetDiffOverlay: (overlay: DiffOverlay | null, scope?: AnalysisScope) => void;
  onClearHighlights: () => void;
  onCopyRefactorContext: (target: RefactorTarget, blastNodes?: string[]) => void;
  onSelectEntity?: (selection: { kind: 'container' | 'file'; id: string }, scope: AnalysisScope) => void;
  onCacheAnalysis?: (scope: AnalysisScope, data: AnalysisResponse) => void;
  onClose: () => void;
  initialTab?: DrawerTab;
  autoDiffTrigger?: number;
}

function getEntityLabel(session: RenderSession, id: string): string {
  const renamed = session.overrides?.renamed?.[id];
  if (renamed) return renamed;
  const c = session.containers.find((x) => x.id === id);
  if (c) return c.label;
  const n = session.nodes.find((x) => x.id === id);
  return n ? n.label : id;
}

function findCycleEdges(session: RenderSession, cycle: string[], scope: AnalysisScope): string[] {
  const pairs = new Set<string>();
  const ring = cycle.length > 1 && cycle[0] !== cycle[cycle.length - 1] ? [...cycle, cycle[0]] : cycle;
  for (let i = 0; i < ring.length - 1; i++) {
    pairs.add(`${ring[i]}->${ring[i + 1]}`);
  }
  return session.edges
    .filter((e) => e.scope === scope && pairs.has(`${e.source}->${e.target}`))
    .map((e) => e.id);
}

function findConnectingEdges(session: RenderSession, nodeIds: Set<string>, scope: AnalysisScope): string[] {
  return session.edges
    .filter((e) => e.scope === scope && nodeIds.has(e.source) && nodeIds.has(e.target))
    .map((e) => e.id);
}

export function AnalysisDrawer({
  session,
  activeContainerId,
  backendOnline,
  hasActiveHighlight,
  diffOverlayActive,
  onHighlight,
  onSetDiffOverlay,
  onClearHighlights,
  onCopyRefactorContext,
  onSelectEntity,
  onCacheAnalysis,
  onClose,
  initialTab,
  autoDiffTrigger = 0,
}: AnalysisDrawerProps) {
  const [tab, setTab] = useState<DrawerTab>(initialTab ?? 'analysis');
  const [scope, setScope] = useState<AnalysisScope>(activeContainerId ? 'lld' : 'hld');

  const [analysis, setAnalysis] = useState<AnalysisResponse | null>(null);
  const [analysisLoading, setAnalysisLoading] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [analysisRefreshKey, setAnalysisRefreshKey] = useState(0);

  const [pathSource, setPathSource] = useState('');
  const [pathTarget, setPathTarget] = useState('');
  const [pathLoading, setPathLoading] = useState(false);
  const [pathError, setPathError] = useState<string | null>(null);
  const [pathResult, setPathResult] = useState<PathResponse | null>(null);

  const [rules, setRules] = useState<RulesResponse | null>(null);
  const [rulesLoading, setRulesLoading] = useState(false);
  const [rulesError, setRulesError] = useState<string | null>(null);

  const [refA, setRefA] = useState('HEAD~1');
  const [refB, setRefB] = useState('HEAD');
  const [diffLoading, setDiffLoading] = useState(false);
  const [diffError, setDiffError] = useState<string | null>(null);
  const [diffResult, setDiffResult] = useState<DiffResponse | null>(null);

  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const copyTimerRef = useRef<number | null>(null);
  const pathReqRef = useRef(0);
  const rulesReqRef = useRef(0);
  const diffReqRef = useRef(0);
  const lastAutoDiffRef = useRef(0);

  const sessionId = session.session.id;
  const canDiff = session.session.source_type === 'local' && !session.session.is_demo;

  useEffect(() => () => {
    if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
  }, []);

  const flashCopied = (key: string) => {
    setCopiedKey(key);
    if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    copyTimerRef.current = window.setTimeout(() => setCopiedKey(null), 1500);
  };

  const pathOptions = useMemo(() => {
    if (scope === 'hld') {
      return session.containers
        .filter((c) => c.id !== 'c_tests')
        .map((c) => ({ id: c.id, label: session.overrides?.renamed?.[c.id] ?? c.label }));
    }
    return session.nodes
      .filter((n) => n.container_id !== 'c_tests')
      .map((n) => ({ id: n.id, label: `${session.overrides?.renamed?.[n.id] ?? n.label} (${n.id})` }));
  }, [session, scope]);

  useEffect(() => {
    setPathSource((prev) => (pathOptions.some((o) => o.id === prev) ? prev : pathOptions[0]?.id ?? ''));
    setPathTarget((prev) => (pathOptions.some((o) => o.id === prev) ? prev : pathOptions[1]?.id ?? pathOptions[0]?.id ?? ''));
    setPathResult(null);
    setPathError(null);
  }, [pathOptions, sessionId, scope]);

  useEffect(() => {
    setAnalysis(null);
    setAnalysisError(null);
    setRules(null);
    setRulesError(null);
    setDiffResult(null);
    setDiffError(null);
  }, [sessionId]);

  useEffect(() => {
    if (initialTab) setTab(initialTab);
  }, [initialTab]);

  useEffect(() => {
    if (!backendOnline || tab !== 'analysis') return;
    let cancelled = false;
    setAnalysisLoading(true);
    setAnalysisError(null);
    fetchAnalysis(sessionId, scope)
      .then((data) => {
        if (cancelled) return;
        setAnalysis(data);
        onCacheAnalysis?.(scope, data);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setAnalysis(null);
        setAnalysisError(err instanceof Error ? err.message : 'Failed to load graph analysis.');
      })
      .finally(() => {
        if (!cancelled) setAnalysisLoading(false);
      });
    return () => { cancelled = true; };
  }, [backendOnline, tab, sessionId, scope, analysisRefreshKey, onCacheAnalysis]);

  const runRulesCheck = async () => {
    if (!backendOnline) return;
    const reqId = ++rulesReqRef.current;
    setRulesLoading(true);
    setRulesError(null);
    try {
      const res = await evaluateSessionRules(sessionId, scope);
      if (rulesReqRef.current !== reqId) return;
      setRules(res);
    } catch (err: unknown) {
      if (rulesReqRef.current !== reqId) return;
      setRules(null);
      setRulesError(err instanceof Error ? err.message : 'Failed to evaluate rules.');
    } finally {
      if (rulesReqRef.current === reqId) setRulesLoading(false);
    }
  };

  useEffect(() => {
    if (!backendOnline || tab !== 'rules') return;
    void runRulesCheck();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [backendOnline, tab, sessionId, scope]);

  const handleScopeChange = (next: AnalysisScope) => {
    if (next === scope) return;
    diffReqRef.current += 1;
    setScope(next);
    setDiffResult(null);
    setDiffError(null);
    setDiffLoading(false);
    if (diffOverlayActive) onSetDiffOverlay(null);
  };

  const handleFindPath = async () => {
    if (!backendOnline || !pathSource || !pathTarget) return;
    const reqId = ++pathReqRef.current;
    setPathLoading(true);
    setPathError(null);
    try {
      const res = await fetchShortestPath(sessionId, pathSource, pathTarget, scope);
      if (pathReqRef.current !== reqId) return;
      setPathResult(res);
      if (res.found) {
        onHighlight(res.path, res.edges, scope);
      } else {
        onClearHighlights();
      }
    } catch (err: unknown) {
      if (pathReqRef.current !== reqId) return;
      setPathResult(null);
      setPathError(err instanceof Error ? err.message : 'Failed to find path.');
    } finally {
      if (pathReqRef.current === reqId) setPathLoading(false);
    }
  };

  const handleCompareDiff = async (overrideA?: string, overrideB?: string) => {
    if (!backendOnline || !canDiff) return;
    const a = (overrideA ?? refA).trim();
    const b = (overrideB ?? refB).trim();
    if (!a || !b) {
      setDiffError('Enter both base and target Git refs.');
      return;
    }
    const reqId = ++diffReqRef.current;
    setDiffLoading(true);
    setDiffError(null);
    try {
      const res = await diffSessionRefs(sessionId, a, b, scope);
      if (diffReqRef.current !== reqId) return;
      setDiffResult(res);
      onSetDiffOverlay(null);
    } catch (err: unknown) {
      if (diffReqRef.current !== reqId) return;
      setDiffResult(null);
      setDiffError(err instanceof Error ? err.message : 'Failed to compare Git refs.');
    } finally {
      if (diffReqRef.current === reqId) setDiffLoading(false);
    }
  };

  useEffect(() => {
    if (!autoDiffTrigger || autoDiffTrigger === lastAutoDiffRef.current) return;
    if (!backendOnline || !canDiff) return;
    lastAutoDiffRef.current = autoDiffTrigger;
    setTab('diff');
    setRefA('HEAD~1');
    setRefB('HEAD');
    void handleCompareDiff('HEAD~1', 'HEAD');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoDiffTrigger, backendOnline, canDiff]);

  const handleToggleDiffOverlay = () => {
    if (!diffResult) return;
    if (diffOverlayActive) {
      onSetDiffOverlay(null);
    } else {
      onSetDiffOverlay(
        {
          addedEdges: diffResult.added_edges.map(({ source, target }) => ({ source, target })),
          addedNodes: diffResult.added_nodes,
          cycleNodes: Array.from(new Set(diffResult.new_cycles.flat())),
        },
        diffResult.scope
      );
    }
  };

  const handleCopyText = async (text: string, key: string) => {
    try {
      await navigator.clipboard.writeText(text);
      flashCopied(key);
    } catch {
      // Clipboard may be unavailable in restricted contexts
    }
  };

  const hasClearable = hasActiveHighlight || diffOverlayActive;

  return (
    <aside className="w-80 xl:w-96 shrink-0 border-l border-line bg-surface flex flex-col min-h-0 overflow-hidden text-xs">
      <div className="p-3.5 border-b border-line flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <Activity className="w-4 h-4 text-accent shrink-0" />
          <span className="font-semibold text-fg text-sm truncate">Graph Analysis</span>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {hasClearable && (
            <button
              type="button"
              onClick={onClearHighlights}
              className="px-2 py-1 rounded-lg border border-line bg-canvas hover:bg-elevated text-[11px] font-medium text-muted hover:text-fg transition-colors cursor-pointer"
            >
              Clear
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            title="Close analysis drawer"
            aria-label="Close analysis drawer"
            className="w-7 h-7 flex items-center justify-center rounded-md text-muted hover:text-fg hover:bg-elevated cursor-pointer transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      <div className="px-3.5 py-2.5 border-b border-line flex items-center justify-between gap-2">
        <div role="tablist" aria-label="Analysis sections" className="inline-flex bg-elevated border border-line p-0.5 rounded-lg">
          {([
            ['analysis', 'Analysis'],
            ['rules', 'Rules'],
            ['diff', 'Diff'],
          ] as const).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={tab === id}
              onClick={() => setTab(id)}
              className={`px-2.5 py-1 rounded-md text-[11px] font-medium transition-colors cursor-pointer ${
                tab === id ? 'bg-surface text-fg border border-line' : 'text-muted hover:text-fg'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="inline-flex bg-elevated border border-line p-0.5 rounded-lg" aria-label="Analysis scope">
          {(['hld', 'lld'] as const).map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed={scope === s}
              onClick={() => handleScopeChange(s)}
              className={`px-2 py-1 rounded-md text-[10px] font-mono uppercase transition-colors cursor-pointer ${
                scope === s ? 'bg-accent text-white' : 'text-muted hover:text-fg'
              }`}
            >
              {s}
            </button>
          ))}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-3.5 space-y-4">
        {!backendOnline && (
          <div className="p-3 rounded-xl border border-dashed border-inferred bg-canvas text-inferred text-[11px] leading-relaxed">
            Start the local backend (127.0.0.1:8000) to run graph analysis, rules, and git diffs.
          </div>
        )}

        {tab === 'analysis' && (
          <>
            {analysisLoading && (
              <div className="flex items-center gap-2 text-muted text-[11px] py-2">
                <Loader2 className="w-3.5 h-3.5 animate-spin text-accent" />
                <span>Computing {scope.toUpperCase()} metrics...</span>
              </div>
            )}

            {analysisError && (
              <div role="alert" className="p-2.5 rounded-xl border border-dashed border-inferred bg-canvas text-inferred text-[11px] flex items-start gap-2">
                <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                <span>{analysisError}</span>
              </div>
            )}

            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h2 className="text-[11px] font-semibold uppercase tracking-wider text-muted">
                  Cycles ({analysis?.cycles.length ?? 0})
                </h2>
                {backendOnline && (
                  <button
                    type="button"
                    onClick={() => setAnalysisRefreshKey((k) => k + 1)}
                    aria-label="Refresh analysis"
                    className="p-1 rounded text-muted hover:text-fg hover:bg-elevated cursor-pointer transition-colors"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${analysisLoading ? 'animate-spin' : ''}`} />
                  </button>
                )}
              </div>
              {!analysis || analysis.cycles.length === 0 ? (
                <div className="p-2.5 rounded-xl border border-line bg-canvas text-muted text-[11px]">
                  {backendOnline ? 'No circular dependencies detected.' : 'Unavailable in Demo Mode.'}
                </div>
              ) : (
                <div className="space-y-2">
                  {analysis.cycles.map((cycle, idx) => {
                    const uniqueNodes = Array.from(new Set(cycle));
                    const closed = cycle.length > 1 && cycle[0] !== cycle[cycle.length - 1] ? [...cycle, cycle[0]] : cycle;
                    const chain = closed.map((id) => getEntityLabel(session, id)).join(' -> ');
                    const copyKey = `cycle-${idx}`;
                    return (
                      <div key={copyKey} className="p-2.5 rounded-xl border border-dashed border-inferred bg-canvas space-y-2">
                        <div className="font-mono text-[11px] text-fg break-words leading-relaxed">{chain}</div>
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <button
                            type="button"
                            onClick={() => onHighlight(uniqueNodes, findCycleEdges(session, cycle, scope), scope)}
                            className="px-2 py-1 rounded-lg bg-accent hover:bg-accent-hover text-white text-[11px] font-medium cursor-pointer transition-colors"
                          >
                            Highlight Loop
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              onCopyRefactorContext({ kind: 'cycle', nodes: uniqueNodes, scope });
                              flashCopied(copyKey);
                            }}
                            className="px-2 py-1 rounded-lg border border-line bg-surface hover:bg-elevated text-fg text-[11px] font-medium inline-flex items-center gap-1 cursor-pointer transition-colors"
                          >
                            {copiedKey === copyKey ? <Check className="w-3 h-3 text-verified" /> : <Copy className="w-3 h-3 text-muted" />}
                            <span>{copiedKey === copyKey ? 'Copied' : 'Copy Context'}</span>
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            <section className="space-y-2">
              <h2 className="text-[11px] font-semibold uppercase tracking-wider text-muted">
                Hotspots ({analysis?.hotspots.length ?? 0})
              </h2>
              {!analysis || analysis.hotspots.length === 0 ? (
                <div className="p-2.5 rounded-xl border border-line bg-canvas text-muted text-[11px]">
                  {backendOnline ? 'No nodes available for metrics.' : 'Unavailable in Demo Mode.'}
                </div>
              ) : (
                <div className="rounded-xl border border-line bg-canvas overflow-x-auto">
                  <table className="w-full text-left border-collapse text-[11px]">
                    <thead>
                      <tr className="border-b border-line text-muted font-medium">
                        <th className="py-1.5 px-2">Node</th>
                        <th className="py-1.5 px-1.5 text-right">Ca</th>
                        <th className="py-1.5 px-1.5 text-right">Ce</th>
                        <th className="py-1.5 px-1.5 text-right">I</th>
                        <th className="py-1.5 px-2 text-right">Blast</th>
                      </tr>
                    </thead>
                    <tbody>
                      {analysis.hotspots.slice(0, 12).map((row) => (
                        <tr
                          key={row.id}
                          onClick={() => {
                            const blastNodes = analysis.nodes[row.id]?.blast_nodes ?? [];
                            const nodeSet = new Set([row.id, ...blastNodes]);
                            onSelectEntity?.({ kind: scope === 'hld' ? 'container' : 'file', id: row.id }, scope);
                            onHighlight(Array.from(nodeSet), findConnectingEdges(session, nodeSet, scope), scope);
                          }}
                          className="border-b border-line last:border-b-0 hover:bg-elevated cursor-pointer transition-colors"
                          title={`Click to highlight blast radius for ${row.label}`}
                        >
                          <td className="py-1.5 px-2 font-mono text-fg truncate max-w-[120px]">{session.overrides?.renamed?.[row.id] ?? row.label}</td>
                          <td className="py-1.5 px-1.5 text-right text-muted tabular-nums">{row.ca}</td>
                          <td className="py-1.5 px-1.5 text-right text-muted tabular-nums">{row.ce}</td>
                          <td className="py-1.5 px-1.5 text-right text-muted tabular-nums">{row.instability.toFixed(2)}</td>
                          <td className="py-1.5 px-2 text-right font-semibold text-fg tabular-nums">{row.blast_radius}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="space-y-2">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
                <Route className="w-3.5 h-3.5" />
                <span>Shortest Path</span>
              </div>
              <div className="p-2.5 rounded-xl border border-line bg-canvas space-y-2">
                <label className="block space-y-1">
                  <span className="text-[10px] uppercase text-muted">Source</span>
                  <select
                    value={pathSource}
                    onChange={(e) => setPathSource(e.target.value)}
                    disabled={!backendOnline || pathOptions.length === 0}
                    className="w-full px-2 py-1.5 rounded-lg border border-line bg-surface text-fg text-[11px] disabled:opacity-50"
                  >
                    {pathOptions.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
                  </select>
                </label>
                <label className="block space-y-1">
                  <span className="text-[10px] uppercase text-muted">Target</span>
                  <select
                    value={pathTarget}
                    onChange={(e) => setPathTarget(e.target.value)}
                    disabled={!backendOnline || pathOptions.length === 0}
                    className="w-full px-2 py-1.5 rounded-lg border border-line bg-surface text-fg text-[11px] disabled:opacity-50"
                  >
                    {pathOptions.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
                  </select>
                </label>
                <button
                  type="button"
                  onClick={() => void handleFindPath()}
                  disabled={!backendOnline || pathLoading || !pathSource || !pathTarget}
                  className="w-full py-1.5 px-3 rounded-lg bg-accent hover:bg-accent-hover text-white text-[11px] font-medium inline-flex items-center justify-center gap-1.5 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  {pathLoading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  <span>Find Path</span>
                </button>
                {pathError && <div role="alert" className="text-[11px] text-inferred">{pathError}</div>}
                {pathResult && (
                  pathResult.found ? (
                    <div className="p-2 rounded-lg border border-solid border-verified bg-surface space-y-1">
                      <div className="text-[10px] font-semibold text-verified uppercase">
                        {pathResult.hops} {pathResult.hops === 1 ? 'hop' : 'hops'}
                      </div>
                      <div className="font-mono text-[11px] text-fg break-words">
                        {pathResult.path.map((id) => getEntityLabel(session, id)).join(' -> ')}
                      </div>
                    </div>
                  ) : (
                    <div className="p-2 rounded-lg border border-line bg-surface text-[11px] text-muted">
                      No verified path found.
                    </div>
                  )
                )}
              </div>
            </section>
          </>
        )}

        {tab === 'rules' && (
          <section className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
                <ShieldCheck className="w-3.5 h-3.5" />
                <span>Rules ({scope.toUpperCase()})</span>
              </div>
              <button
                type="button"
                onClick={() => void runRulesCheck()}
                disabled={!backendOnline || rulesLoading}
                className="px-2.5 py-1 rounded-lg bg-accent hover:bg-accent-hover text-white text-[11px] font-medium inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
              >
                {rulesLoading && <Loader2 className="w-3 h-3 animate-spin" />}
                <span>Run Checks</span>
              </button>
            </div>

            {rulesError && (
              <div role="alert" className="p-2.5 rounded-xl border border-dashed border-inferred bg-canvas text-inferred text-[11px]">
                {rulesError}
              </div>
            )}

            {rules && !rules.config_found && (
              <div className="p-3 rounded-xl border border-line bg-canvas space-y-2.5">
                <p className="text-[11px] text-muted leading-relaxed">
                  No <code className="font-mono text-fg">.orbiarch.toml</code> found in the repository root. Add one to enforce architectural rules:
                </p>
                <pre className="p-2.5 rounded-lg border border-line bg-surface font-mono text-[10px] text-fg overflow-x-auto leading-relaxed select-text">
                  {SAMPLE_ORBIARCH_TOML}
                </pre>
                <button
                  type="button"
                  onClick={() => void handleCopyText(SAMPLE_ORBIARCH_TOML, 'toml')}
                  className="px-2.5 py-1 rounded-lg border border-line bg-surface hover:bg-elevated text-fg text-[11px] font-medium inline-flex items-center gap-1.5 cursor-pointer transition-colors"
                >
                  {copiedKey === 'toml' ? <Check className="w-3 h-3 text-verified" /> : <Copy className="w-3 h-3 text-muted" />}
                  <span>{copiedKey === 'toml' ? 'Copied' : 'Copy Sample Config'}</span>
                </button>
              </div>
            )}

            {rules && rules.config_found && (
              <div className="space-y-2.5">
                {session.session.stats.total_code_files ? (
                  <p className="text-[11px] text-inferred">
                    Partial graph: {session.session.stats.files_scanned} of {session.session.stats.total_code_files} files checked
                  </p>
                ) : null}
                <div className="flex items-center justify-between p-2.5 rounded-xl border border-line bg-canvas">
                  <span className="text-[11px] font-medium text-fg">Overall Status</span>
                  <span
                    className={`px-2 py-0.5 rounded text-[10px] font-semibold border ${
                      rules.passed ? 'border-solid border-verified text-verified' : 'border-dashed border-inferred text-inferred'
                    }`}
                  >
                    {rules.passed ? 'PASS' : 'FAIL'}
                  </span>
                </div>
                {rules.checks.length === 0 ? (
                  <div className="p-2.5 rounded-xl border border-line bg-canvas text-muted text-[11px]">
                    No active rules defined in .orbiarch.toml.
                  </div>
                ) : (
                  <div className="space-y-2">
                    {rules.checks.map((chk) => {
                      const hasOffenders = chk.offending_nodes.length > 0 || chk.offending_edges.length > 0;
                      return (
                        <div
                          key={chk.id}
                          className={`p-2.5 rounded-xl bg-canvas border space-y-1.5 ${
                            chk.passed ? 'border-solid border-line' : 'border-dashed border-inferred'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-medium text-fg text-[11px] truncate">{chk.label}</span>
                            <span
                              className={`shrink-0 px-1.5 py-0.5 rounded text-[9px] font-semibold border ${
                                chk.passed ? 'border-solid border-verified text-verified' : 'border-dashed border-inferred text-inferred'
                              }`}
                            >
                              {chk.passed ? 'PASS' : 'FAIL'}
                            </span>
                          </div>
                          <p className="text-[11px] text-muted leading-relaxed break-words">{chk.detail}</p>
                          {hasOffenders && (
                            <button
                              type="button"
                              onClick={() => onHighlight(chk.offending_nodes, chk.offending_edges, scope)}
                              className="px-2 py-1 rounded-lg bg-accent hover:bg-accent-hover text-white text-[11px] font-medium cursor-pointer transition-colors"
                            >
                              Highlight
                            </button>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}
          </section>
        )}

        {tab === 'diff' && (
          <section className="space-y-3">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
              <GitCompareArrows className="w-3.5 h-3.5" />
              <span>Git Diff ({scope.toUpperCase()})</span>
            </div>

            {!canDiff ? (
              <div className="p-3 rounded-xl border border-line bg-canvas text-muted text-[11px] leading-relaxed">
                Git diff is available for scanned local repositories only.
              </div>
            ) : (
              <>
                <div className="p-2.5 rounded-xl border border-line bg-canvas space-y-2">
                  <div className="grid grid-cols-2 gap-2">
                    <label className="space-y-1">
                      <span className="text-[10px] uppercase text-muted">Base Ref</span>
                      <input
                        type="text"
                        value={refA}
                        onChange={(e) => setRefA(e.target.value)}
                        placeholder="HEAD~1"
                        className="w-full px-2 py-1.5 rounded-lg border border-line bg-surface text-fg font-mono text-[11px]"
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="text-[10px] uppercase text-muted">Target Ref</span>
                      <input
                        type="text"
                        value={refB}
                        onChange={(e) => setRefB(e.target.value)}
                        placeholder="HEAD"
                        className="w-full px-2 py-1.5 rounded-lg border border-line bg-surface text-fg font-mono text-[11px]"
                      />
                    </label>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleCompareDiff()}
                    disabled={!backendOnline || diffLoading}
                    className="w-full py-1.5 px-3 rounded-lg bg-accent hover:bg-accent-hover text-white text-[11px] font-medium inline-flex items-center justify-center gap-1.5 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                  >
                    {diffLoading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                    <span>Compare</span>
                  </button>
                </div>

                {diffError && (
                  <div role="alert" className="p-2.5 rounded-xl border border-dashed border-inferred bg-canvas text-inferred text-[11px]">
                    {diffError}
                  </div>
                )}

                {diffResult && (
                  <div className="space-y-3">
                    {(session.session.stats.total_code_files || diffResult.partial) ? (
                      <p className="text-[11px] text-inferred">Partial graph: diff reflects scanned file cap.</p>
                    ) : null}
                    <div className="grid grid-cols-2 gap-1.5 text-[11px]">
                      <div className="p-2 rounded-lg border border-solid border-verified bg-canvas text-verified font-mono">
                        +{diffResult.added_nodes.length} nodes
                      </div>
                      <div className="p-2 rounded-lg border border-line bg-canvas text-muted font-mono">
                        -{diffResult.removed_nodes.length} nodes
                      </div>
                      <div className="p-2 rounded-lg border border-solid border-verified bg-canvas text-verified font-mono">
                        +{diffResult.added_edges.length} edges
                      </div>
                      <div className="p-2 rounded-lg border border-line bg-canvas text-muted font-mono">
                        -{diffResult.removed_edges.length} edges
                      </div>
                      <div className={`p-2 rounded-lg bg-canvas font-mono border ${diffResult.new_cycles.length > 0 ? 'border-dashed border-inferred text-inferred' : 'border-line text-muted'}`}>
                        {diffResult.new_cycles.length} new cycle{diffResult.new_cycles.length === 1 ? '' : 's'}
                      </div>
                      <div className="p-2 rounded-lg border border-line bg-canvas text-verified font-mono">
                        {diffResult.resolved_cycles.length} resolved
                      </div>
                    </div>

                    <div className="flex items-center gap-1.5 flex-wrap">
                      <button
                        type="button"
                        aria-pressed={diffOverlayActive}
                        onClick={handleToggleDiffOverlay}
                        className={`px-2.5 py-1.5 rounded-lg text-[11px] font-medium border cursor-pointer transition-colors ${
                          diffOverlayActive
                            ? 'bg-accent border-accent text-white'
                            : 'bg-canvas border-line text-fg hover:bg-elevated'
                        }`}
                      >
                        {diffOverlayActive ? 'Hide Overlay' : 'Overlay on Canvas'}
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleCopyText(diffResult.markdown, 'diff-md')}
                        className="px-2.5 py-1.5 rounded-lg border border-line bg-canvas hover:bg-elevated text-fg text-[11px] font-medium inline-flex items-center gap-1 cursor-pointer transition-colors"
                      >
                        {copiedKey === 'diff-md' ? <Check className="w-3.5 h-3.5 text-verified" /> : <Copy className="w-3.5 h-3.5 text-muted" />}
                        <span>{copiedKey === 'diff-md' ? 'Copied' : 'Copy PR Markdown'}</span>
                      </button>
                    </div>

                    {diffResult.blast_deltas.length > 0 && (
                      <div className="space-y-1.5">
                        <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Blast-Radius Deltas</h3>
                        <div className="rounded-xl border border-line bg-canvas overflow-x-auto">
                          <table className="w-full text-left border-collapse text-[11px]">
                            <thead>
                              <tr className="border-b border-line text-muted font-medium">
                                <th className="py-1.5 px-2">Node</th>
                                <th className="py-1.5 px-1.5 text-right">Before</th>
                                <th className="py-1.5 px-1.5 text-right">After</th>
                                <th className="py-1.5 px-2 text-right">Delta</th>
                              </tr>
                            </thead>
                            <tbody>
                              {diffResult.blast_deltas.slice(0, 12).map((d) => (
                                <tr key={d.id} className="border-b border-line last:border-b-0">
                                  <td className="py-1.5 px-2 font-mono text-fg truncate max-w-[120px]">{d.label}</td>
                                  <td className="py-1.5 px-1.5 text-right text-muted tabular-nums">{d.before}</td>
                                  <td className="py-1.5 px-1.5 text-right text-fg tabular-nums">{d.after}</td>
                                  <td className={`py-1.5 px-2 text-right font-semibold tabular-nums ${d.delta > 0 ? 'text-inferred' : d.delta < 0 ? 'text-verified' : 'text-muted'}`}>
                                    {d.delta > 0 ? `+${d.delta}` : d.delta}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}

                    {diffResult.removed_edges.length > 0 && (
                      <div className="space-y-1.5">
                        <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">
                          Removed Edges ({diffResult.removed_edges.length})
                        </h3>
                        <div className="space-y-1">
                          {diffResult.removed_edges.slice(0, 15).map((e, i) => (
                            <div key={`${e.source}-${e.target}-${i}`} className="p-2 rounded-lg border border-line bg-canvas font-mono text-[10px] text-muted break-words">
                              {e.source} -&gt; {e.target}{e.label ? ` (${e.label})` : ''}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </>
            )}
          </section>
        )}
      </div>
    </aside>
  );
}

export default AnalysisDrawer;
