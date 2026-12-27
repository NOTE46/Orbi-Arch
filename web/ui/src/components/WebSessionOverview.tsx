import { type FormEvent, useEffect, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Braces,
  Check,
  ChevronDown,
  Compass,
  Copy,
  Download,
  ExternalLink,
  FileCode2,
  Image,
  Loader2,
  Search,
  Settings,
  X,
} from 'lucide-react';
import { OrbiEmblem } from '@shared/components/Launcher';
import type { AnalysisScope } from '@shared/types/analysis';
import type { WebApiError } from '../lib/api';
import type { WebScanPayload } from '../types/web';
import type { SettingsModalTab } from './WebSettingsModal';

const CLI_CMD = 'orbi-arch scan . --install-packs --open';
const RELEASES_URL = 'https://github.com/NOTE46/Orbi-Arch/releases';

export interface WebSessionOverviewProps {
  payload: WebScanPayload | null;
  repoInput: string;
  onRepoInputChange: (val: string) => void;
  onSubmitScan: (rawRepo: string) => void;
  onGoHome: () => void;
  onOpenSettings: (tab: SettingsModalTab) => void;
  isLoading: boolean;
  cacheStatus: string;
  error: WebApiError | null;
  retrySeconds: number;
  onDismissError: () => void;
  scope: AnalysisScope;
  onSelectScope: (scope: AnalysisScope) => void;
  activeContainerId: string | null;
  showExternalNodes: boolean;
  startHereOpen: boolean;
  onToggleStartHere: () => void;
  drawerOpen: boolean;
  onToggleDrawer: () => void;
  isDark: boolean;
}

export function WebSessionOverview({
  payload,
  repoInput,
  onRepoInputChange,
  onSubmitScan,
  onGoHome,
  onOpenSettings,
  isLoading,
  cacheStatus,
  error,
  retrySeconds,
  onDismissError,
  scope,
  onSelectScope,
  activeContainerId,
  showExternalNodes,
  startHereOpen,
  onToggleStartHere,
  drawerOpen,
  onToggleDrawer,
  isDark,
}: WebSessionOverviewProps) {
  const [exportOpen, setExportOpen] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const exportMenuRef = useRef<HTMLDivElement | null>(null);
  const timerRef = useRef<number | null>(null);

  useEffect(() => () => {
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
  }, []);

  useEffect(() => {
    if (!exportOpen) return;
    const onDown = (e: MouseEvent) => {
      if (exportMenuRef.current && !exportMenuRef.current.contains(e.target as Node)) setExportOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setExportOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [exportOpen]);

  const flashCopied = (key: string) => {
    setCopiedKey(key);
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => setCopiedKey(null), 1500);
  };

  const handleFormSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!repoInput.trim() || isLoading || retrySeconds > 0) return;
    onSubmitScan(repoInput);
  };

  const copyText = async (text: string, key: string) => {
    try {
      await navigator.clipboard.writeText(text);
      flashCopied(key);
    } catch {
      // Clipboard may be restricted
    }
  };

  const doExport = async (
    action: (exp: typeof import('@shared/lib/exportGraph')) => Promise<void> | void,
    fallbackErr: string
  ) => {
    if (!payload) return;
    try {
      setExportOpen(false);
      setExportError(null);
      const exp = await import('@shared/lib/exportGraph');
      await action(exp);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : fallbackErr);
    }
  };

  const handleDownloadJson = () => {
    if (!payload) return;
    setExportOpen(false);
    const blob = new Blob([JSON.stringify(payload.session, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${payload.session.session.name.toLowerCase().replace(/[^a-z0-9]+/g, '-') || 'orbi-session'}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const stats = payload?.session.session.stats;
  const repoName = payload?.session.session.name ?? '';
  const commitSha = payload?.session.session.commit_sha ?? '';
  const isPartial = Boolean(stats?.total_code_files && stats.total_code_files > stats.files_scanned);
  const canRetry = retrySeconds <= 0;

  return (
    <div className="shrink-0">
      <header className="border-b border-line bg-surface px-4 py-2.5 flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex items-center gap-2.5 min-w-0 flex-wrap">
          <button
            type="button"
            onClick={onGoHome}
            title="Back to start page"
            className="inline-flex items-center gap-1.5 font-semibold text-sm text-fg hover:text-accent transition-colors shrink-0 cursor-pointer"
          >
            <OrbiEmblem className="w-4 h-4 text-accent" />
            <span className="tracking-tight">ORBI-ARCH</span>
          </button>

          {payload && (
            <div className="flex items-center gap-1.5 min-w-0">
              <div className="w-[1px] h-4 bg-line shrink-0" />
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-line bg-elevated text-[11px] font-mono text-fg min-w-0 max-w-[240px]">
                <span className="truncate">{repoName}</span>
                {commitSha && <span className="text-muted shrink-0">@ {commitSha}</span>}
              </span>
              {cacheStatus && (
                <span className="hidden lg:inline-flex px-1.5 py-0.5 rounded border border-line bg-canvas font-mono text-[10px] text-muted">
                  {cacheStatus}
                </span>
              )}
              {isPartial && stats?.total_code_files ? (
                <span className="hidden xl:inline-flex px-2 py-0.5 rounded border border-dashed border-inferred text-inferred bg-canvas text-[10px] font-medium tabular-nums">
                  {stats.files_scanned}/{stats.total_code_files} files
                </span>
              ) : null}
            </div>
          )}

          <form onSubmit={handleFormSubmit} className="flex items-center gap-1.5">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-muted absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={repoInput}
                onChange={(e) => onRepoInputChange(e.target.value)}
                placeholder="Switch owner/repo"
                aria-label="Switch GitHub repository"
                spellCheck={false}
                className="w-44 sm:w-52 pl-8 pr-2.5 py-1.5 rounded-lg border border-line bg-canvas text-xs text-fg font-mono placeholder:text-muted/70 focus:border-accent focus:outline-none"
              />
            </div>
            <button
              type="submit"
              disabled={isLoading || !canRetry || !repoInput.trim()}
              className="px-2.5 py-1.5 rounded-lg bg-accent hover:bg-accent-hover text-white text-xs font-medium inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed transition-colors shrink-0"
            >
              {isLoading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>{!canRetry ? `${retrySeconds}s` : 'Scan'}</span>
            </button>
          </form>
        </div>

        <div className="flex items-center gap-1.5 flex-wrap shrink-0">
          <div className="inline-flex bg-elevated border border-line p-0.5 rounded-lg" aria-label="Graph scope">
            {(['hld', 'lld'] as const).map((s) => (
              <button
                key={s}
                type="button"
                aria-pressed={scope === s}
                disabled={!payload || payload.session.nodes.length === 0}
                onClick={() => onSelectScope(s)}
                className={`px-2 py-1 rounded-md text-[10px] font-mono uppercase cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed transition-colors ${
                  scope === s ? 'bg-accent text-white' : 'text-muted hover:text-fg'
                }`}
              >
                {s}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={onToggleStartHere}
            aria-pressed={startHereOpen}
            disabled={!payload || payload.session.nodes.length === 0}
            className={`px-2.5 py-1.5 rounded-lg border text-xs font-medium inline-flex items-center gap-1 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed transition-colors ${
              startHereOpen
                ? 'border-accent bg-elevated text-fg'
                : 'border-line bg-canvas text-muted hover:text-fg hover:bg-elevated'
            }`}
          >
            <Compass className="w-3.5 h-3.5" />
            <span>Start here</span>
          </button>

          <button
            type="button"
            onClick={onToggleDrawer}
            aria-pressed={drawerOpen}
            disabled={!payload}
            className={`px-2.5 py-1.5 rounded-lg border text-xs font-medium inline-flex items-center gap-1 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed transition-colors ${
              drawerOpen
                ? 'border-accent bg-elevated text-fg'
                : 'border-line bg-canvas text-muted hover:text-fg hover:bg-elevated'
            }`}
          >
            <Activity className="w-3.5 h-3.5" />
            <span>Analysis</span>
          </button>

          <div className="relative" ref={exportMenuRef}>
            <button
              type="button"
              onClick={() => setExportOpen((p) => !p)}
              disabled={!payload}
              aria-haspopup="menu"
              aria-expanded={exportOpen}
              className="px-2.5 py-1.5 rounded-lg border border-line bg-canvas hover:bg-elevated text-xs font-medium text-muted hover:text-fg inline-flex items-center gap-1 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              {copiedKey === 'mermaid' ? <Check className="w-3.5 h-3.5 text-verified" /> : <Download className="w-3.5 h-3.5" />}
              <span>{copiedKey === 'mermaid' ? 'Copied' : 'Export'}</span>
              <ChevronDown className="w-3 h-3" />
            </button>
            {exportOpen && payload && (
              <div role="menu" className="absolute right-0 mt-1.5 w-48 rounded-xl border border-line bg-surface p-1 shadow-lg z-30">
                <button
                  type="button"
                  role="menuitem"
                  onClick={() =>
                    void doExport(async (exp) => {
                      await navigator.clipboard.writeText(
                        exp.buildMermaidDiagram(payload.session, activeContainerId, showExternalNodes)
                      );
                      flashCopied('mermaid');
                    }, 'Failed to copy Mermaid diagram.')
                  }
                  className="w-full text-left px-2.5 py-1.5 rounded-lg text-xs font-medium text-fg hover:bg-elevated flex items-center gap-2 cursor-pointer"
                >
                  <Copy className="w-3.5 h-3.5 text-muted" />
                  <span>Copy Mermaid</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() =>
                    void doExport((exp) => {
                      exp.downloadSvg(
                        exp.buildArchitectureSvg(payload.session, activeContainerId, showExternalNodes, isDark),
                        `${exp.slugifyFilename(payload.session.session.name)}-${activeContainerId ? 'lld' : 'hld'}.svg`
                      );
                    }, 'Failed to download SVG.')
                  }
                  className="w-full text-left px-2.5 py-1.5 rounded-lg text-xs font-medium text-fg hover:bg-elevated flex items-center gap-2 cursor-pointer"
                >
                  <FileCode2 className="w-3.5 h-3.5 text-muted" />
                  <span>Download SVG</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() =>
                    void doExport(async (exp) => {
                      await exp.downloadPngFromSvg(
                        exp.buildArchitectureSvg(payload.session, activeContainerId, showExternalNodes, isDark),
                        `${exp.slugifyFilename(payload.session.session.name)}-${activeContainerId ? 'lld' : 'hld'}.png`,
                        2
                      );
                    }, 'Failed to download PNG.')
                  }
                  className="w-full text-left px-2.5 py-1.5 rounded-lg text-xs font-medium text-fg hover:bg-elevated flex items-center gap-2 cursor-pointer"
                >
                  <Image className="w-3.5 h-3.5 text-muted" />
                  <span>Download PNG (2x)</span>
                </button>
                <div className="my-1 border-t border-line" />
                <button
                  type="button"
                  role="menuitem"
                  onClick={handleDownloadJson}
                  className="w-full text-left px-2.5 py-1.5 rounded-lg text-xs font-medium text-fg hover:bg-elevated flex items-center gap-2 cursor-pointer"
                >
                  <Braces className="w-3.5 h-3.5 text-muted" />
                  <span>Download JSON</span>
                </button>
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={() => onOpenSettings('display')}
            aria-label="Open settings and help"
            title="Settings & Help"
            className="p-1.5 rounded-lg border border-line bg-canvas hover:bg-elevated text-muted hover:text-fg cursor-pointer transition-colors"
          >
            <Settings className="w-3.5 h-3.5" />
          </button>
        </div>
      </header>

      {isPartial && stats?.total_code_files ? (
        <div className="xl:hidden border-b border-dashed border-inferred bg-surface px-4 py-1.5 text-[11px] text-inferred">
          Partial scan: {stats.files_scanned} of {stats.total_code_files} files
        </div>
      ) : null}

      {error && (
        <div
          role="alert"
          className="border-b border-dashed border-inferred bg-surface px-4 py-2 flex flex-wrap items-center justify-between gap-2 text-xs text-inferred"
        >
          <div className="flex items-start gap-2 min-w-0">
            <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
            <div className="space-y-1">
              <div className="font-medium text-fg">
                {error.message}
                {retrySeconds > 0 ? ` — Retry in ${retrySeconds}s.` : ''}
              </div>
              {(error.kind === 'limit_or_timeout' || error.kind === 'static_preview') && (
                <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted">
                  <span>Run locally:</span>
                  <code className="px-1.5 py-0.5 rounded bg-canvas border border-line font-mono text-fg">{CLI_CMD}</code>
                  <button
                    type="button"
                    onClick={() => void copyText(CLI_CMD, 'cli')}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-line bg-canvas hover:bg-elevated text-fg cursor-pointer"
                  >
                    {copiedKey === 'cli' ? <Check className="w-3 h-3 text-verified" /> : <Copy className="w-3 h-3" />}
                    <span>{copiedKey === 'cli' ? 'Copied' : 'Copy'}</span>
                  </button>
                  <a
                    href={RELEASES_URL}
                    target="_blank"
                    rel="noreferrer"
                    className="text-accent hover:underline inline-flex items-center gap-0.5"
                  >
                    <span>Releases</span>
                    <ExternalLink className="w-3 h-3" />
                  </a>
                </div>
              )}
            </div>
          </div>
          <button
            type="button"
            onClick={onDismissError}
            aria-label="Dismiss message"
            className="p-1 rounded text-muted hover:text-fg hover:bg-elevated cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {exportError && (
        <div role="alert" className="border-b border-dashed border-inferred bg-surface px-4 py-1.5 flex items-center justify-between text-xs text-inferred">
          <span>{exportError}</span>
          <button type="button" onClick={() => setExportError(null)} className="p-1 text-muted hover:text-fg cursor-pointer">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}
    </div>
  );
}
