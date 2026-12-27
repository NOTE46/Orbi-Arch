import { useCallback, useEffect, useRef, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { ArchitectureCanvas } from '@shared/components/graph/ArchitectureCanvas';
import type { CanvasSelection } from '@shared/components/graph/types';
import {
  applyFontSize,
  applyTheme,
  resolveIsDark,
  subscribeSystemTheme,
} from '@shared/lib/theme';
import type { AnalysisScope } from '@shared/types/analysis';
import type { ArchEdge, SessionOverrides } from '@shared/types/schema';
import { StartHerePanel } from './components/StartHerePanel';
import { StartPage } from './components/StartPage';
import { WebAnalysisDrawer } from './components/WebAnalysisDrawer';
import { WebSessionOverview } from './components/WebSessionOverview';
import { type SettingsModalTab, WebSettingsModal } from './components/WebSettingsModal';
import { loadDemoManifest, loadDemoPayload, scanPublicRepo, WebApiError } from './lib/api';
import { loadDisplayPrefs, saveDisplayPrefs, type WebDisplayPrefs } from './lib/prefs';
import type { DemoManifestEntry, WebScanPayload } from './types/web';

type ActiveView = 'start' | 'workspace';
type HistoryMode = 'push' | 'replace' | 'none';

function updateQuery(params: { demo?: string | null; repo?: string | null }, mode: HistoryMode): void {
  if (mode === 'none') return;
  const url = new URL(window.location.href);
  if (params.repo) {
    url.searchParams.set('repo', params.repo);
    url.searchParams.delete('demo');
  } else if (params.demo) {
    url.searchParams.set('demo', params.demo);
    url.searchParams.delete('repo');
  } else {
    url.searchParams.delete('repo');
    url.searchParams.delete('demo');
  }
  const nextHref = url.toString();
  if (mode === 'push') {
    if (window.location.href !== nextHref) {
      window.history.pushState(null, '', nextHref);
    }
  } else {
    window.history.replaceState(null, '', nextHref);
  }
}

export function App() {
  const [view, setView] = useState<ActiveView>(() => {
    const params = new URLSearchParams(window.location.search);
    return params.get('repo')?.trim() || params.get('demo')?.trim() ? 'workspace' : 'start';
  });
  const [demos, setDemos] = useState<DemoManifestEntry[]>([]);
  const [payload, setPayload] = useState<WebScanPayload | null>(null);
  const [repoInput, setRepoInput] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [loadingLabel, setLoadingLabel] = useState('');
  const [cacheStatus, setCacheStatus] = useState('');
  const [error, setError] = useState<WebApiError | null>(null);
  const [retrySeconds, setRetrySeconds] = useState(0);

  const [prefs, setPrefs] = useState<WebDisplayPrefs>(() => loadDisplayPrefs());
  const [isDark, setIsDark] = useState<boolean>(() => resolveIsDark(loadDisplayPrefs().theme));
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsTab, setSettingsTab] = useState<SettingsModalTab>('display');

  const [activeContainerId, setActiveContainerId] = useState<string | null>(null);
  const [selection, setSelection] = useState<CanvasSelection>({ kind: 'none' });
  const [showExternalNodes, setShowExternalNodes] = useState(true);
  const [startHereOpen, setStartHereOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(true);
  const [highlightedNodes, setHighlightedNodes] = useState<string[]>([]);
  const [highlightedEdges, setHighlightedEdges] = useState<string[]>([]);
  const [isFullscreen, setIsFullscreen] = useState(false);

  const requestSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const scope: AnalysisScope = activeContainerId ? 'lld' : 'hld';

  useEffect(() => {
    saveDisplayPrefs(prefs);
    applyTheme(prefs.theme);
    applyFontSize(prefs.fontSize, prefs.customFontSize);
    setIsDark(resolveIsDark(prefs.theme));
    if (prefs.theme !== 'system') return;
    return subscribeSystemTheme((dark) => {
      applyTheme('system');
      setIsDark(dark);
    });
  }, [prefs]);

  useEffect(() => {
    if (retrySeconds <= 0) return;
    const id = window.setInterval(() => {
      setRetrySeconds((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => window.clearInterval(id);
  }, [retrySeconds]);

  const resetViewState = useCallback(() => {
    setActiveContainerId(null);
    setSelection({ kind: 'none' });
    setHighlightedNodes([]);
    setHighlightedEdges([]);
    setStartHereOpen(false);
    setIsFullscreen(false);
  }, []);

  const cancelPendingRequest = useCallback(() => {
    requestSeqRef.current += 1;
    abortRef.current?.abort();
    abortRef.current = null;
  }, []);

  const handleOpenSettings = useCallback((tab: SettingsModalTab) => {
    setSettingsTab(tab);
    setSettingsOpen(true);
  }, []);

  const clearToStartPage = useCallback(
    (historyMode: HistoryMode) => {
      cancelPendingRequest();
      setView('start');
      setPayload(null);
      setCacheStatus('');
      setError(null);
      setRetrySeconds(0);
      setIsLoading(false);
      setLoadingLabel('');
      resetViewState();
      updateQuery({}, historyMode);
    },
    [cancelPendingRequest, resetViewState]
  );

  const handleGoHome = useCallback(() => {
    clearToStartPage('push');
  }, [clearToStartPage]);

  const handleSelectDemo = useCallback(
    async (slug: string, historyMode: HistoryMode = 'push') => {
      cancelPendingRequest();
      const seq = requestSeqRef.current;
      const controller = new AbortController();
      abortRef.current = controller;
      setIsLoading(true);
      setLoadingLabel('Loading demo...');
      setError(null);
      setRetrySeconds(0);
      setCacheStatus('');
      try {
        const data = await loadDemoPayload(slug, controller.signal);
        if (requestSeqRef.current !== seq) return;
        setError(null);
        setRetrySeconds(0);
        setPayload(data);
        setRepoInput(data.session.session.name);
        resetViewState();
        setView('workspace');
        updateQuery({ demo: slug }, historyMode);
      } catch (err) {
        if (requestSeqRef.current !== seq || (err instanceof DOMException && err.name === 'AbortError')) return;
        setError(err instanceof WebApiError ? err : new WebApiError('network', String(err)));
      } finally {
        if (requestSeqRef.current === seq) {
          abortRef.current = null;
          setIsLoading(false);
          setLoadingLabel('');
        }
      }
    },
    [cancelPendingRequest, resetViewState]
  );

  const handleScanRepo = useCallback(
    async (rawRepo: string, historyMode: HistoryMode = 'push') => {
      const clean = rawRepo.trim();
      if (!clean) return;
      cancelPendingRequest();
      const seq = requestSeqRef.current;
      const controller = new AbortController();
      abortRef.current = controller;
      setIsLoading(true);
      setLoadingLabel('Scanning...');
      setError(null);
      setRetrySeconds(0);
      try {
        const { payload: data, cacheStatus: cs } = await scanPublicRepo(clean, controller.signal);
        if (requestSeqRef.current !== seq) return;
        setError(null);
        setRetrySeconds(0);
        setPayload(data);
        setCacheStatus(cs);
        setRepoInput(data.session.session.name);
        resetViewState();
        setView('workspace');
        updateQuery({ repo: data.session.session.name }, historyMode);
      } catch (err) {
        if (requestSeqRef.current !== seq || (err instanceof DOMException && err.name === 'AbortError')) return;
        const apiErr = err instanceof WebApiError ? err : new WebApiError('network', String(err));
        setError(apiErr);
        if (apiErr.retryAfter) setRetrySeconds(apiErr.retryAfter);
      } finally {
        if (requestSeqRef.current === seq) {
          abortRef.current = null;
          setIsLoading(false);
          setLoadingLabel('');
        }
      }
    },
    [cancelPendingRequest, resetViewState]
  );

  useEffect(() => {
    let cancelled = false;
    void loadDemoManifest().then((items) => {
      if (!cancelled) setDemos(items);
    });
    const params = new URLSearchParams(window.location.search);
    const repoParam = params.get('repo')?.trim();
    const demoParam = params.get('demo')?.trim();
    if (repoParam) {
      setRepoInput(repoParam);
      void handleScanRepo(repoParam, 'replace');
    } else if (demoParam) {
      void handleSelectDemo(demoParam, 'replace');
    }
    return () => {
      cancelled = true;
      cancelPendingRequest();
    };
  }, [cancelPendingRequest, handleScanRepo, handleSelectDemo]);

  useEffect(() => {
    const onPopState = () => {
      const params = new URLSearchParams(window.location.search);
      const repoParam = params.get('repo')?.trim();
      const demoParam = params.get('demo')?.trim();
      if (repoParam) {
        setRepoInput(repoParam);
        void handleScanRepo(repoParam, 'none');
      } else if (demoParam) {
        void handleSelectDemo(demoParam, 'none');
      } else {
        clearToStartPage('none');
      }
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, [clearToStartPage, handleScanRepo, handleSelectDemo]);

  const ensureScopeVisible = useCallback(
    (targetScope: AnalysisScope, nodeIds: string[]) => {
      if (!payload) return;
      if (targetScope === 'hld') {
        setActiveContainerId(null);
      } else if (nodeIds.length > 0) {
        const here =
          activeContainerId &&
          payload.session.nodes.some((n) => n.container_id === activeContainerId && nodeIds.includes(n.id));
        if (!here) {
          const match = payload.session.nodes.find((n) => nodeIds.includes(n.id));
          if (match) setActiveContainerId(match.container_id);
        }
      }
    },
    [activeContainerId, payload]
  );

  const handleSelectScope = (nextScope: AnalysisScope) => {
    if (!payload) return;
    if (nextScope === 'hld') {
      setActiveContainerId(null);
      setSelection({ kind: 'none' });
      setHighlightedNodes([]);
      setHighlightedEdges([]);
    } else if (!activeContainerId) {
      const first =
        payload.session.containers.find((c) => c.id !== 'c_tests') ?? payload.session.containers[0];
      if (first) {
        setActiveContainerId(first.id);
        setSelection({ kind: 'none' });
        setHighlightedNodes([]);
        setHighlightedEdges([]);
      }
    }
  };

  const handleHighlight = useCallback(
    (nodes: string[], edges: string[], targetScope: AnalysisScope) => {
      ensureScopeVisible(targetScope, nodes);
      setHighlightedNodes(nodes);
      setHighlightedEdges(edges);
    },
    [ensureScopeVisible]
  );

  const handleFocusNode = (nodeId: string, targetScope: AnalysisScope, blastNodes: string[]) => {
    if (!payload) return;
    const nodeSet = new Set([nodeId, ...blastNodes]);
    const edges = payload.session.edges
      .filter((e) => e.scope === targetScope && nodeSet.has(e.source) && nodeSet.has(e.target))
      .map((e) => e.id);
    ensureScopeVisible(targetScope, [nodeId]);
    setSelection({ kind: targetScope === 'hld' ? 'container' : 'file', id: nodeId });
    setHighlightedNodes(Array.from(nodeSet));
    setHighlightedEdges(edges);
    setDrawerOpen(true);
  };

  const handleFocusCycle = (cycleNodes: string[], targetScope: AnalysisScope) => {
    if (!payload) return;
    const nodeSet = new Set(cycleNodes);
    const edges = payload.session.edges
      .filter((e) => e.scope === targetScope && nodeSet.has(e.source) && nodeSet.has(e.target))
      .map((e) => e.id);
    ensureScopeVisible(targetScope, cycleNodes);
    setHighlightedNodes(cycleNodes);
    setHighlightedEdges(edges);
    setDrawerOpen(true);
  };

  const handleSelectEdge = (edge: ArchEdge) => {
    ensureScopeVisible(edge.scope, [edge.source, edge.target]);
    setSelection({ kind: 'edge', id: edge.id });
    setHighlightedNodes([edge.source, edge.target]);
    setHighlightedEdges([edge.id]);
    setDrawerOpen(true);
  };

  const handleSavePositions = useCallback((positions: SessionOverrides['positions']) => {
    setPayload((prev) =>
      prev
        ? {
            ...prev,
            session: {
              ...prev.session,
              overrides: {
                ...prev.session.overrides,
                positions: { ...(prev.session.overrides?.positions ?? {}), ...positions },
              },
            },
          }
        : prev
    );
  }, []);

  const handleResetViewLayout = useCallback((nodeIdsToClear: string[]) => {
    setPayload((prev) => {
      if (!prev) return prev;
      const nextPositions = { ...(prev.session.overrides?.positions ?? {}) };
      for (const id of nodeIdsToClear) delete nextPositions[id];
      return {
        ...prev,
        session: {
          ...prev.session,
          overrides: { ...prev.session.overrides, positions: nextPositions },
        },
      };
    });
  }, []);

  const hasHighlight = highlightedNodes.length > 0 || highlightedEdges.length > 0;
  const isEmptyRepo = payload !== null && payload.session.session.stats.files_scanned === 0;

  return (
    <div className="h-full flex flex-col bg-canvas text-fg overflow-hidden">
      {view === 'start' ? (
        <div className="flex-1 min-h-0 overflow-y-auto">
          <StartPage
            demos={demos}
            repoInput={repoInput}
            onRepoInputChange={setRepoInput}
            onSubmitScan={(raw) => void handleScanRepo(raw, 'push')}
            onSelectDemo={(slug) => void handleSelectDemo(slug, 'push')}
            isLoading={isLoading}
            loadingLabel={loadingLabel}
            error={error}
            retrySeconds={retrySeconds}
            onDismissError={() => setError(null)}
            onOpenSettings={handleOpenSettings}
          />
        </div>
      ) : (
        <>
          <WebSessionOverview
            payload={payload}
            repoInput={repoInput}
            onRepoInputChange={setRepoInput}
            onSubmitScan={(raw) => void handleScanRepo(raw, 'push')}
            onGoHome={handleGoHome}
            onOpenSettings={handleOpenSettings}
            isLoading={isLoading}
            cacheStatus={cacheStatus}
            error={error}
            retrySeconds={retrySeconds}
            onDismissError={() => setError(null)}
            scope={scope}
            onSelectScope={handleSelectScope}
            activeContainerId={activeContainerId}
            showExternalNodes={showExternalNodes}
            startHereOpen={startHereOpen}
            onToggleStartHere={() => setStartHereOpen((p) => !p)}
            drawerOpen={drawerOpen}
            onToggleDrawer={() => setDrawerOpen((p) => !p)}
            isDark={isDark}
          />

          <main className="flex-1 min-h-0 flex relative overflow-hidden">
            {isLoading && !payload ? (
              <div className="flex-1 flex flex-col items-center justify-center gap-2 text-xs text-muted">
                <Loader2 className="w-6 h-6 animate-spin text-accent" />
                <span>{loadingLabel || 'Loading architecture map...'}</span>
              </div>
            ) : !payload ? (
              <div className="flex-1 flex flex-col items-center justify-center gap-3 p-6 text-xs text-muted">
                <span>Could not load this repository or demo snapshot.</span>
                <button
                  type="button"
                  onClick={handleGoHome}
                  className="px-3.5 py-2 rounded-xl bg-accent hover:bg-accent-hover text-white font-medium cursor-pointer transition-colors"
                >
                  Back to start page
                </button>
              </div>
            ) : isEmptyRepo ? (
              <div className="flex-1 flex items-center justify-center p-6 overflow-y-auto">
                <div className="max-w-lg w-full rounded-2xl border border-line bg-surface p-6 space-y-4 text-xs">
                  <h1 className="text-base font-semibold text-fg">No supported source files scanned</h1>
                  <p className="text-muted leading-relaxed">
                    <span className="font-mono text-fg">{payload.session.session.name}</span> yielded 0 AST-supported source files.
                  </p>
                  {payload.scan_meta.detected_unsupported_exts.length > 0 && (
                    <div className="space-y-1.5">
                      <div className="text-[10px] font-semibold uppercase tracking-wider text-muted">
                        Detected unsupported extensions
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {payload.scan_meta.detected_unsupported_exts.map((ext) => (
                          <span
                            key={ext}
                            className="px-2 py-0.5 rounded border border-dashed border-inferred bg-canvas font-mono text-[11px] text-inferred"
                          >
                            {ext}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                  <div className="space-y-1.5">
                    <div className="text-[10px] font-semibold uppercase tracking-wider text-muted">
                      Supported languages ({payload.scan_meta.supported_languages.length})
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {payload.scan_meta.supported_languages.map((lang) => (
                        <span
                          key={lang}
                          className="px-2 py-0.5 rounded border border-line bg-elevated text-[11px] text-fg"
                        >
                          {lang}
                        </span>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            ) : (
              <>
                <div className={isFullscreen ? 'fixed inset-0 z-50 bg-canvas web-canvas-root' : 'flex-1 min-w-0 h-full relative web-canvas-root'}>
                  <ArchitectureCanvas
                    session={payload.session}
                    activeContainerId={activeContainerId}
                    selection={selection}
                    showExternalNodes={showExternalNodes}
                    onSelect={setSelection}
                    onEnterContainer={(cId) => {
                      setActiveContainerId(cId);
                      setSelection({ kind: 'none' });
                    }}
                    onExitToHld={() => {
                      setActiveContainerId(null);
                      setSelection({ kind: 'none' });
                    }}
                    onJumpToExternalNode={(cId, nId) => {
                      setActiveContainerId(cId);
                      setSelection({ kind: 'file', id: nId });
                    }}
                    onToggleExternalNodes={() => setShowExternalNodes((p) => !p)}
                    onSavePositions={handleSavePositions}
                    onResetViewLayout={handleResetViewLayout}
                    isFullscreen={isFullscreen}
                    onToggleFullscreen={() => setIsFullscreen((p) => !p)}
                    inspectorOpen={drawerOpen}
                    onToggleInspector={() => setDrawerOpen((p) => !p)}
                    highlightedNodes={highlightedNodes}
                    highlightedEdges={highlightedEdges}
                  />

                  {!isFullscreen && startHereOpen && (
                    <StartHerePanel
                      session={payload.session}
                      analysis={payload.analysis[scope]}
                      scope={scope}
                      onFocusNode={handleFocusNode}
                      onFocusCycle={handleFocusCycle}
                      onSelectEdge={handleSelectEdge}
                      onClose={() => setStartHereOpen(false)}
                    />
                  )}
                </div>

                {!isFullscreen && drawerOpen && (
                  <WebAnalysisDrawer
                    payload={payload}
                    scope={scope}
                    selection={selection}
                    hasHighlight={hasHighlight}
                    onHighlight={handleHighlight}
                    onClearHighlights={() => {
                      setHighlightedNodes([]);
                      setHighlightedEdges([]);
                    }}
                    onSelectEntity={(sel, targetScope) => {
                      if (sel.kind !== 'none') ensureScopeVisible(targetScope, [sel.id]);
                      setSelection(sel);
                    }}
                    onClose={() => setDrawerOpen(false)}
                  />
                )}
              </>
            )}
          </main>
        </>
      )}

      <WebSettingsModal
        open={settingsOpen}
        initialTab={settingsTab}
        prefs={prefs}
        onUpdatePrefs={setPrefs}
        onClose={() => setSettingsOpen(false)}
      />
    </div>
  );
}
