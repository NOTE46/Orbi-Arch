import { Activity, ArrowRightLeft, Layers, X } from 'lucide-react';
import type { AnalysisResponse, AnalysisScope } from '@shared/types/analysis';
import type { ArchEdge, RenderSession } from '@shared/types/schema';

export interface StartHerePanelProps {
  session: RenderSession;
  analysis: AnalysisResponse;
  scope: AnalysisScope;
  onFocusNode: (nodeId: string, scope: AnalysisScope, blastNodes: string[]) => void;
  onFocusCycle: (nodes: string[], scope: AnalysisScope) => void;
  onSelectEdge: (edge: ArchEdge) => void;
  onClose: () => void;
}

function displayLabel(session: RenderSession, id: string): string {
  const cont = session.containers.find((c) => c.id === id);
  if (cont) return cont.label;
  const node = session.nodes.find((n) => n.id === id);
  return node ? node.label : id;
}

export function StartHerePanel({
  session,
  analysis,
  scope,
  onFocusNode,
  onFocusCycle,
  onSelectEdge,
  onClose,
}: StartHerePanelProps) {
  const topNodes = [...analysis.hotspots]
    .sort((a, b) => b.ca - a.ca || b.blast_radius - a.blast_radius || a.id.localeCompare(b.id))
    .slice(0, 5);

  const crossEdges = session.edges
    .filter((e) => e.provenance === 'verified' && e.scope === 'hld')
    .slice(0, 6);

  const httpEdges = session.edges
    .filter((e) => e.provenance === 'verified' && e.scope === 'lld' && e.label.startsWith('HTTP '))
    .slice(0, 4);

  const keyEdges = httpEdges.length > 0 ? [...httpEdges, ...crossEdges].slice(0, 6) : crossEdges;

  return (
    <aside
      aria-label="Start here"
      className="absolute top-16 left-4 z-20 w-72 max-h-[calc(100%-120px)] overflow-y-auto rounded-xl border border-line bg-surface shadow-lg p-3.5 space-y-3.5 text-xs"
    >
      <div className="flex items-center justify-between gap-2 pb-2 border-b border-line">
        <div className="flex items-center gap-1.5 font-semibold text-fg">
          <Layers className="w-3.5 h-3.5 text-accent shrink-0" />
          <span>Start here ({scope.toUpperCase()})</span>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Dismiss Start here"
          className="p-1 rounded-md text-muted hover:text-fg hover:bg-elevated cursor-pointer transition-colors"
        >
          <X className="w-3.5 h-3.5" />
        </button>
      </div>

      <section className="space-y-1.5">
        <h2 className="text-[10px] font-semibold uppercase tracking-wider text-muted">
          Most depended-on
        </h2>
        {topNodes.length === 0 ? (
          <p className="text-[11px] text-muted">No modules in this scope.</p>
        ) : (
          <div className="space-y-1">
            {topNodes.map((row) => (
              <button
                key={row.id}
                type="button"
                onClick={() => onFocusNode(row.id, scope, analysis.nodes[row.id]?.blast_nodes ?? [])}
                className="w-full flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg bg-canvas hover:bg-elevated border border-line text-left cursor-pointer transition-colors"
              >
                <span className="font-mono text-[11px] text-fg truncate">{row.label}</span>
                <span className="shrink-0 text-[10px] text-muted tabular-nums">
                  Ca {row.ca} &middot; B {row.blast_radius}
                </span>
              </button>
            ))}
          </div>
        )}
      </section>

      <section className="space-y-1.5">
        <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-muted">
          <Activity className="w-3 h-3" />
          <span>Cycles ({analysis.cycles.length})</span>
        </div>
        {analysis.cycles.length === 0 ? (
          <p className="text-[11px] text-verified">0 cycles detected</p>
        ) : (
          <div className="space-y-1">
            {analysis.cycles.slice(0, 4).map((cycle, idx) => {
              const unique = Array.from(new Set(cycle));
              return (
                <button
                  key={`${idx}-${unique.join('-')}`}
                  type="button"
                  onClick={() => onFocusCycle(unique, scope)}
                  className="w-full px-2 py-1.5 rounded-lg border border-dashed border-inferred bg-canvas hover:bg-elevated text-left font-mono text-[10px] text-fg break-words cursor-pointer transition-colors"
                >
                  {unique.map((id) => displayLabel(session, id)).join(' <-> ')}
                </button>
              );
            })}
          </div>
        )}
      </section>

      <section className="space-y-1.5">
        <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-muted">
          <ArrowRightLeft className="w-3 h-3" />
          <span>Cross-boundary &amp; API calls</span>
        </div>
        {keyEdges.length === 0 ? (
          <p className="text-[11px] text-muted">No cross-boundary verified edges.</p>
        ) : (
          <div className="space-y-1">
            {keyEdges.map((edge) => (
              <button
                key={edge.id}
                type="button"
                onClick={() => onSelectEdge(edge)}
                className="w-full px-2 py-1.5 rounded-lg bg-canvas hover:bg-elevated border border-line text-left cursor-pointer transition-colors space-y-0.5"
              >
                <div className="font-mono text-[10px] text-fg truncate">
                  {displayLabel(session, edge.source)} -&gt; {displayLabel(session, edge.target)}
                </div>
                <div className="text-[10px] text-muted truncate">
                  {edge.label || 'connects to'} ({edge.provenance === 'verified' ? edge.evidence.length : 0} evidence)
                </div>
              </button>
            ))}
          </div>
        )}
      </section>
    </aside>
  );
}
