import { useEffect, useState } from 'react';
import { Activity, ExternalLink, FileCode2, ShieldCheck, Target, X } from 'lucide-react';
import type { AnalysisScope } from '@shared/types/analysis';
import type { CanvasSelection } from '@shared/components/graph/types';
import { LanguageBar } from '@shared/components/graph/LanguageBar';
import type { WebScanPayload } from '../types/web';
import { buildGitHubFileUrl } from '../lib/api';

type DrawerTab = 'inspector' | 'blast' | 'metrics' | 'rules';

export interface WebAnalysisDrawerProps {
  payload: WebScanPayload;
  scope: AnalysisScope;
  selection: CanvasSelection;
  initialTab?: DrawerTab;
  hasHighlight: boolean;
  onHighlight: (nodes: string[], edges: string[], scope: AnalysisScope) => void;
  onClearHighlights: () => void;
  onSelectEntity: (sel: CanvasSelection, scope: AnalysisScope) => void;
  onClose: () => void;
}

function entityLabel(payload: WebScanPayload, id: string): string {
  const c = payload.session.containers.find((x) => x.id === id);
  if (c) return c.label;
  const n = payload.session.nodes.find((x) => x.id === id);
  return n ? n.label : id;
}

export function WebAnalysisDrawer({
  payload,
  scope,
  selection,
  initialTab,
  hasHighlight,
  onHighlight,
  onClearHighlights,
  onSelectEntity,
  onClose,
}: WebAnalysisDrawerProps) {
  const [tab, setTab] = useState<DrawerTab>(initialTab ?? 'metrics');
  const analysis = payload.analysis[scope];
  const { session, scan_meta: scanMeta, rules_report: rulesReport } = payload;

  useEffect(() => {
    if (initialTab) setTab(initialTab);
  }, [initialTab]);

  useEffect(() => {
    if (selection.kind !== 'none') setTab('inspector');
  }, [selection]);

  const selectedNodeId =
    selection.kind === 'container' || selection.kind === 'file' ? selection.id : null;
  const selectedContainer =
    selection.kind === 'container' ? session.containers.find((c) => c.id === selection.id) ?? null : null;
  const selectedFile =
    selection.kind === 'file' ? session.nodes.find((n) => n.id === selection.id) ?? null : null;
  const selectedEdge =
    selection.kind === 'edge' ? session.edges.find((e) => e.id === selection.id) ?? null : null;

  const blastTargetId =
    selectedNodeId && analysis.nodes[selectedNodeId] ? selectedNodeId : analysis.hotspots[0]?.id ?? null;
  const blastEntry = blastTargetId ? analysis.nodes[blastTargetId] ?? null : null;

  const highlightNodeWithBlast = (id: string, targetScope: AnalysisScope) => {
    const entry = payload.analysis[targetScope].nodes[id];
    const nodes = entry ? [id, ...entry.blast_nodes] : [id];
    const nodeSet = new Set(nodes);
    const edges = session.edges
      .filter((e) => e.scope === targetScope && nodeSet.has(e.source) && nodeSet.has(e.target))
      .map((e) => e.id);
    onHighlight(nodes, edges, targetScope);
  };

  const highlightCycle = (cycle: string[]) => {
    const unique = Array.from(new Set(cycle));
    const pairs = new Set<string>();
    const ring = cycle.length > 1 && cycle[0] !== cycle[cycle.length - 1] ? [...cycle, cycle[0]] : cycle;
    for (let i = 0; i < ring.length - 1; i++) pairs.add(`${ring[i]}->${ring[i + 1]}`);
    const edges = session.edges
      .filter((e) => e.scope === scope && pairs.has(`${e.source}->${e.target}`))
      .map((e) => e.id);
    onHighlight(unique, edges, scope);
  };

  const rulesScopeLabel = (rulesReport?.scope ?? 'hld').toUpperCase();

  return (
    <aside className="w-80 xl:w-96 shrink-0 border-l border-line bg-surface flex flex-col min-h-0 overflow-hidden text-xs">
      <div className="p-3 border-b border-line flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <Activity className="w-4 h-4 text-accent shrink-0" />
          <span className="font-semibold text-fg text-sm truncate">Analysis ({scope.toUpperCase()})</span>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {hasHighlight && (
            <button
              type="button"
              onClick={onClearHighlights}
              className="px-2 py-1 rounded-lg border border-line bg-canvas hover:bg-elevated text-[11px] font-medium text-muted hover:text-fg cursor-pointer"
            >
              Clear
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            aria-label="Close analysis drawer"
            className="p-1 rounded-md text-muted hover:text-fg hover:bg-elevated cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      <div className="px-3 py-2 border-b border-line">
        <div role="tablist" aria-label="Analysis tabs" className="grid grid-cols-4 bg-elevated border border-line p-0.5 rounded-lg gap-0.5">
          {([
            ['inspector', 'Inspector'],
            ['blast', 'Blast'],
            ['metrics', 'Hotspots'],
            ['rules', 'Rules'],
          ] as const).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={tab === id}
              onClick={() => setTab(id)}
              className={`px-1.5 py-1 rounded-md text-[10px] font-medium transition-colors cursor-pointer ${
                tab === id ? 'bg-surface text-fg border border-line' : 'text-muted hover:text-fg'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-3.5 space-y-4">
        {tab === 'inspector' && (
          <div className="space-y-3">
            {selection.kind === 'none' && (
              <>
                <p className="text-[11px] text-muted leading-relaxed">
                  Click any container, file, or edge on the canvas to inspect symbols and verified GitHub evidence lines.
                </p>
                <LanguageBar nodes={session.nodes} />
              </>
            )}

            {selectedContainer && (
              <div className="p-3 rounded-xl border border-line bg-canvas space-y-2">
                <div className="text-[10px] uppercase font-mono text-accent">{selectedContainer.category}</div>
                <div className="text-sm font-semibold text-fg">{selectedContainer.label}</div>
                <p className="text-[11px] text-muted">{selectedContainer.summary}</p>
                <button
                  type="button"
                  onClick={() => highlightNodeWithBlast(selectedContainer.id, 'hld')}
                  className="px-2.5 py-1 rounded-lg bg-accent hover:bg-accent-hover text-white text-[11px] font-medium cursor-pointer"
                >
                  Highlight Blast Radius
                </button>
              </div>
            )}

            {selectedFile && (
              <div className="p-3 rounded-xl border border-line bg-canvas space-y-2.5">
                <div className="flex items-center gap-1.5 text-[10px] font-mono text-accent uppercase">
                  <FileCode2 className="w-3.5 h-3.5" />
                  <span>{selectedFile.language}</span>
                </div>
                <div className="text-sm font-semibold text-fg break-all">{selectedFile.label}</div>
                <div className="font-mono text-[10px] text-muted break-all">{selectedFile.id}</div>
                {(() => {
                  const href = buildGitHubFileUrl(scanMeta, session.session.name, selectedFile.id);
                  return href ? (
                    <a
                      href={href}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-[11px] text-accent hover:underline"
                    >
                      <span>View on GitHub</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  ) : null;
                })()}
                <div className="flex items-center gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => highlightNodeWithBlast(selectedFile.id, 'lld')}
                    className="px-2.5 py-1 rounded-lg bg-accent hover:bg-accent-hover text-white text-[11px] font-medium cursor-pointer"
                  >
                    Highlight Blast Radius
                  </button>
                </div>
                {selectedFile.symbols.length > 0 && (
                  <div className="pt-2 border-t border-line space-y-1">
                    <div className="text-[10px] uppercase font-semibold text-muted">Symbols ({selectedFile.symbols.length})</div>
                    {selectedFile.symbols.map((sym, i) => {
                      const symUrl = buildGitHubFileUrl(scanMeta, session.session.name, selectedFile.id, sym.line);
                      return (
                        <div key={`${sym.name}-${sym.line}-${i}`} className="flex items-center justify-between gap-2 text-[11px]">
                          <span className="font-mono text-fg truncate">{sym.name}</span>
                          {symUrl ? (
                            <a href={symUrl} target="_blank" rel="noreferrer" className="text-[10px] font-mono text-accent hover:underline shrink-0">
                              L{sym.line}
                            </a>
                          ) : (
                            <span className="text-[10px] font-mono text-muted shrink-0">L{sym.line}</span>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {selectedEdge && (
              <div className="p-3 rounded-xl border border-line bg-canvas space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10px] font-semibold uppercase text-verified">{selectedEdge.provenance}</span>
                  <span className="text-[10px] font-mono text-muted">{selectedEdge.scope.toUpperCase()}</span>
                </div>
                <div className="font-mono text-[11px] text-fg break-all">
                  {entityLabel(payload, selectedEdge.source)} -&gt; {entityLabel(payload, selectedEdge.target)}
                </div>
                {selectedEdge.label && <div className="text-[11px] text-muted">{selectedEdge.label}</div>}
                {selectedEdge.provenance === 'verified' && (
                  <div className="pt-2 border-t border-line space-y-1">
                    <div className="text-[10px] uppercase font-semibold text-muted">
                      Evidence ({selectedEdge.evidence.length})
                    </div>
                    {selectedEdge.evidence.slice(0, 25).map((ev, idx) => {
                      const href = buildGitHubFileUrl(scanMeta, session.session.name, ev.file, ev.line);
                      return (
                        <div key={`${ev.file}-${ev.line}-${idx}`} className="font-mono text-[10px] truncate">
                          {href ? (
                            <a
                              href={href}
                              target="_blank"
                              rel="noreferrer"
                              className="text-accent hover:underline inline-flex items-center gap-1"
                            >
                              <span>{ev.file}:{ev.line}</span>
                              <ExternalLink className="w-2.5 h-2.5 shrink-0" />
                            </a>
                          ) : (
                            <span className="text-muted">{ev.file}:{ev.line}</span>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {tab === 'blast' && (
          <div className="space-y-3">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
              <Target className="w-3.5 h-3.5" />
              <span>Blast Radius ({scope.toUpperCase()})</span>
            </div>
            {scanMeta.truncated && (
              <p className="text-[11px] text-inferred">
                Partial graph: {scanMeta.files_scanned} of {scanMeta.total_code_files} files scanned.
              </p>
            )}
            {!blastEntry ? (
              <div className="p-2.5 rounded-xl border border-line bg-canvas text-muted text-[11px]">
                No nodes available in this scope.
              </div>
            ) : (
              <div className="space-y-2.5">
                <div className="p-3 rounded-xl border border-line bg-canvas space-y-2">
                  <div className="font-semibold text-fg break-all">{blastEntry.label}</div>
                  <div className="grid grid-cols-4 gap-1.5 text-center text-[10px]">
                    <div className="p-1.5 rounded bg-surface border border-line">
                      <div className="text-muted">Ca</div>
                      <div className="font-semibold text-fg tabular-nums">{blastEntry.ca}</div>
                    </div>
                    <div className="p-1.5 rounded bg-surface border border-line">
                      <div className="text-muted">Ce</div>
                      <div className="font-semibold text-fg tabular-nums">{blastEntry.ce}</div>
                    </div>
                    <div className="p-1.5 rounded bg-surface border border-line">
                      <div className="text-muted">I</div>
                      <div className="font-semibold text-fg tabular-nums">{blastEntry.instability.toFixed(2)}</div>
                    </div>
                    <div className="p-1.5 rounded bg-surface border border-line">
                      <div className="text-muted">Blast</div>
                      <div className="font-semibold text-accent tabular-nums">{blastEntry.blast_radius}</div>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => highlightNodeWithBlast(blastEntry.id, scope)}
                    className="w-full py-1.5 rounded-lg bg-accent hover:bg-accent-hover text-white text-[11px] font-medium cursor-pointer"
                  >
                    Highlight on Canvas
                  </button>
                </div>

                {blastEntry.blast_nodes.length === 0 ? (
                  <p className="text-[11px] text-muted">No downstream verified dependents.</p>
                ) : (
                  <div className="space-y-1">
                    <div className="text-[10px] uppercase font-semibold text-muted">
                      Downstream Dependents ({blastEntry.blast_nodes.length})
                    </div>
                    {blastEntry.blast_nodes.map((nid) => (
                      <button
                        key={nid}
                        type="button"
                        onClick={() => {
                          onSelectEntity({ kind: scope === 'hld' ? 'container' : 'file', id: nid }, scope);
                          highlightNodeWithBlast(nid, scope);
                        }}
                        className="w-full text-left px-2 py-1.5 rounded-lg border border-line bg-canvas hover:bg-elevated font-mono text-[10px] text-fg truncate cursor-pointer"
                      >
                        {nid}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {tab === 'metrics' && (
          <div className="space-y-4">
            {scanMeta.truncated && (
              <p className="text-[11px] text-inferred">
                Partial graph: {scanMeta.files_scanned} of {scanMeta.total_code_files} files scanned.
              </p>
            )}
            <section className="space-y-2">
              <h2 className="text-[11px] font-semibold uppercase tracking-wider text-muted">
                Cycles ({analysis.cycles.length})
              </h2>
              {analysis.cycles.length === 0 ? (
                <div className="p-2.5 rounded-xl border border-line bg-canvas text-verified text-[11px]">
                  No circular dependencies detected.
                </div>
              ) : (
                <div className="space-y-1.5">
                  {analysis.cycles.map((cycle, idx) => (
                    <div key={`${idx}-${cycle.join('-')}`} className="p-2.5 rounded-xl border border-dashed border-inferred bg-canvas space-y-1.5">
                      <div className="font-mono text-[10px] text-fg break-words">
                        {cycle.map((id) => entityLabel(payload, id)).join(' <-> ')}
                      </div>
                      <button
                        type="button"
                        onClick={() => highlightCycle(cycle)}
                        className="px-2 py-1 rounded-lg bg-accent hover:bg-accent-hover text-white text-[10px] font-medium cursor-pointer"
                      >
                        Highlight Loop
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </section>

            <section className="space-y-2">
              <h2 className="text-[11px] font-semibold uppercase tracking-wider text-muted">
                Hotspots ({analysis.hotspots.length})
              </h2>
              {analysis.hotspots.length === 0 ? (
                <div className="p-2.5 rounded-xl border border-line bg-canvas text-muted text-[11px]">
                  No nodes available for metrics.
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
                      {analysis.hotspots.slice(0, 15).map((row) => (
                        <tr
                          key={row.id}
                          onClick={() => {
                            onSelectEntity({ kind: scope === 'hld' ? 'container' : 'file', id: row.id }, scope);
                            highlightNodeWithBlast(row.id, scope);
                          }}
                          className="border-b border-line last:border-b-0 hover:bg-elevated cursor-pointer"
                        >
                          <td className="py-1.5 px-2 font-mono text-fg truncate max-w-[120px]">{row.label}</td>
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
          </div>
        )}

        {tab === 'rules' && (
          <section className="space-y-3">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
              <ShieldCheck className="w-3.5 h-3.5" />
              <span>Rules ({rulesScopeLabel})</span>
            </div>
            {scanMeta.truncated && (
              <p className="text-[11px] text-inferred">
                Partial graph: {scanMeta.files_scanned} of {scanMeta.total_code_files} files checked.
              </p>
            )}
            {!rulesReport || !rulesReport.config_found ? (
              <div className="p-3 rounded-xl border border-line bg-canvas text-[11px] text-muted leading-relaxed">
                No <code className="font-mono text-fg">.orbiarch.toml</code> file found in this repository.
              </div>
            ) : (
              <div className="space-y-2.5">
                <div className="flex items-center justify-between gap-2 p-2.5 rounded-xl border border-line bg-canvas">
                  <span className="text-[11px] font-medium text-fg">Status</span>
                  {rulesReport.status === 'passed' ? (
                    <span className="px-2 py-0.5 rounded text-[10px] font-semibold border border-solid border-verified text-verified">
                      Passed ({rulesScopeLabel})
                    </span>
                  ) : rulesReport.status === 'incomplete' ? (
                    <span className="px-2 py-0.5 rounded text-[10px] font-semibold border border-dashed border-inferred text-inferred">
                      Incomplete ({rulesScopeLabel} &middot; partial scan)
                    </span>
                  ) : (
                    <span className="px-2 py-0.5 rounded text-[10px] font-semibold border border-dashed border-inferred text-inferred">
                      Failed ({rulesScopeLabel}{rulesReport.partial ? ' · partial scan' : ''})
                    </span>
                  )}
                </div>

                {rulesReport.error && (
                  <div className="p-2.5 rounded-xl border border-dashed border-inferred bg-canvas text-[11px] text-inferred">
                    {rulesReport.error}
                  </div>
                )}

                {rulesReport.checks.map((chk) => (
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
                    <p className="text-[11px] text-muted break-words">{chk.detail}</p>
                    {(chk.offending_nodes.length > 0 || chk.offending_edges.length > 0) && (
                      <button
                        type="button"
                        onClick={() => onHighlight(chk.offending_nodes, chk.offending_edges, rulesReport.scope)}
                        className="px-2 py-1 rounded-lg bg-accent hover:bg-accent-hover text-white text-[10px] font-medium cursor-pointer"
                      >
                        Highlight
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </section>
        )}
      </div>
    </aside>
  );
}
