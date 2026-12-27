import { type FormEvent, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Check,
  Copy,
  ExternalLink,
  HelpCircle,
  Loader2,
  Settings,
  X,
} from 'lucide-react';
import { OrbiEmblem } from '@shared/components/Launcher';
import type { WebApiError } from '../lib/api';
import type { DemoManifestEntry } from '../types/web';
import type { SettingsModalTab } from './WebSettingsModal';

const REPO_URL = 'https://github.com/NOTE46/Orbi-Arch';
const RELEASES_URL = 'https://github.com/NOTE46/Orbi-Arch/releases';
const CLI_CMD = 'orbi-arch scan . --install-packs --open';
const OWNER_REPO_RE = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;
const GITHUB_URL_RE = /^https:\/\/github\.com\/([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+?)(?:\.git)?\/?$/i;

function validatePublicRepoInput(raw: string): string | null {
  const value = raw.trim();
  if (!value) return 'Enter a public GitHub repository such as fastapi/fastapi.';
  if (/\s/.test(value)) return 'Repository URL or slug cannot contain spaces.';
  if (OWNER_REPO_RE.test(value)) {
    const [owner, repo] = value.split('/');
    if (owner === '.' || owner === '..' || repo === '.' || repo === '..') {
      return 'Owner and repository name cannot be "." or "..".';
    }
    return null;
  }
  const match = GITHUB_URL_RE.exec(value);
  if (!match) {
    return 'Use owner/repo or https://github.com/owner/repo.';
  }
  const [, owner, repo] = match;
  if (owner === '.' || owner === '..' || repo === '.' || repo === '..') {
    return 'Owner and repository name cannot be "." or "..".';
  }
  return null;
}

export interface StartPageProps {
  demos: DemoManifestEntry[];
  repoInput: string;
  onRepoInputChange: (val: string) => void;
  onSubmitScan: (rawRepo: string) => void;
  onSelectDemo: (slug: string) => void;
  isLoading: boolean;
  loadingLabel: string;
  error: WebApiError | null;
  retrySeconds: number;
  onDismissError: () => void;
  onOpenSettings: (tab: SettingsModalTab) => void;
}

export function StartPage({
  demos,
  repoInput,
  onRepoInputChange,
  onSubmitScan,
  onSelectDemo,
  isLoading,
  loadingLabel,
  error,
  retrySeconds,
  onDismissError,
  onOpenSettings,
}: StartPageProps) {
  const [validationError, setValidationError] = useState<string | null>(null);
  const [copiedCli, setCopiedCli] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const timerRef = useRef<number | null>(null);

  useEffect(() => () => {
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
  }, []);

  const canRetry = retrySeconds <= 0;

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (isLoading || !canRetry) return;
    const err = validatePublicRepoInput(repoInput);
    if (err) {
      setValidationError(err);
      inputRef.current?.focus();
      return;
    }
    setValidationError(null);
    onSubmitScan(repoInput.trim());
  };

  const handleCopyCli = async () => {
    try {
      await navigator.clipboard.writeText(CLI_CMD);
      setCopiedCli(true);
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
      timerRef.current = window.setTimeout(() => setCopiedCli(false), 1500);
    } catch {
      // Clipboard may be restricted
    }
  };

  return (
    <div className="min-h-full flex flex-col bg-canvas text-fg orbi-hero-glow">
      <header className="w-full max-w-5xl mx-auto px-5 py-4 flex items-center justify-between gap-4 shrink-0">
        <div className="flex items-center gap-2 font-semibold text-sm text-fg">
          <OrbiEmblem className="w-5 h-5 text-accent" />
          <span className="tracking-tight">ORBI-ARCH</span>
        </div>
        <nav className="flex items-center gap-1.5" aria-label="Top navigation">
          <button
            type="button"
            onClick={() => onOpenSettings('help')}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-line bg-surface hover:bg-elevated text-xs font-medium text-muted hover:text-fg cursor-pointer transition-colors"
          >
            <HelpCircle className="w-3.5 h-3.5" />
            <span>Help</span>
          </button>
          <button
            type="button"
            onClick={() => onOpenSettings('display')}
            aria-label="Open settings"
            className="p-1.5 rounded-lg border border-line bg-surface hover:bg-elevated text-muted hover:text-fg cursor-pointer transition-colors"
          >
            <Settings className="w-3.5 h-3.5" />
          </button>
          <a
            href={REPO_URL}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-line bg-surface hover:bg-elevated text-xs font-medium text-muted hover:text-fg transition-colors"
          >
            <span>GitHub</span>
            <ExternalLink className="w-3 h-3" />
          </a>
        </nav>
      </header>

      <main className="flex-1 flex flex-col justify-center px-5 py-8">
        <div className="w-full max-w-2xl mx-auto space-y-6">
          <div className="flex flex-col items-center text-center space-y-3">
            <div className="inline-flex items-center px-3 py-1 rounded-full bg-surface border border-line text-xs text-muted font-medium">
              Public GitHub Explorer
            </div>
            <h1 className="text-4xl sm:text-5xl font-bold tracking-tight leading-[1.08] text-fg">
              Map any GitHub<br />architecture in seconds.
            </h1>
            <p className="text-sm sm:text-base text-muted max-w-lg leading-relaxed">
              Explore any public GitHub repository&apos;s modules, file dependencies, API connections, and change impact.
            </p>
          </div>

          <section className="bg-surface border border-line rounded-2xl p-5 shadow-sm space-y-3">
            <form onSubmit={handleSubmit} className="space-y-2.5" noValidate>
              <label htmlFor="start-repo-input" className="block text-xs font-medium text-muted">
                Public GitHub repository URL or <span className="font-mono text-fg">owner/repo</span>
              </label>
              <div className="flex flex-col sm:flex-row gap-2">
                <input
                  ref={inputRef}
                  id="start-repo-input"
                  type="text"
                  value={repoInput}
                  onChange={(e) => {
                    onRepoInputChange(e.target.value);
                    if (validationError) setValidationError(null);
                    if (error) onDismissError();
                  }}
                  placeholder="https://github.com/fastapi/fastapi or fastapi/fastapi"
                  autoComplete="off"
                  spellCheck={false}
                  aria-invalid={Boolean(validationError)}
                  className="flex-1 min-w-0 px-3.5 py-2.5 rounded-xl border border-line bg-canvas text-sm text-fg font-mono placeholder:text-muted/65 focus:border-accent focus:outline-none"
                />
                <button
                  type="submit"
                  disabled={isLoading || !canRetry}
                  className="px-5 py-2.5 rounded-xl bg-accent hover:bg-accent-hover text-white text-sm font-medium inline-flex items-center justify-center gap-2 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed transition-colors shrink-0"
                >
                  {isLoading ? (
                    <>
                      <Loader2 className="w-4 h-4 animate-spin" />
                      <span>{loadingLabel || 'Scanning...'}</span>
                    </>
                  ) : !canRetry ? (
                    <span>Retry in {retrySeconds}s</span>
                  ) : (
                    <>
                      <span>Scan</span>
                      <ArrowRight className="w-4 h-4" />
                    </>
                  )}
                </button>
              </div>
            </form>

            {validationError && (
              <p role="alert" className="text-xs text-inferred flex items-center gap-1.5">
                <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                <span>{validationError}</span>
              </p>
            )}

            {error && (
              <div
                role="alert"
                className="rounded-xl border border-dashed border-inferred bg-canvas p-3 flex items-start justify-between gap-2 text-xs text-inferred"
              >
                <div className="flex items-start gap-2 min-w-0">
                  <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                  <div className="space-y-2 min-w-0">
                    <div className="font-medium text-fg leading-snug">
                      {error.message}
                      {retrySeconds > 0 ? ` Retry available in ${retrySeconds}s.` : ''}
                    </div>
                    {(error.kind === 'limit_or_timeout' || error.kind === 'static_preview') && (
                      <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted">
                        <span>Run locally:</span>
                        <code className="px-2 py-0.5 rounded bg-surface border border-line font-mono text-fg">
                          {CLI_CMD}
                        </code>
                        <button
                          type="button"
                          onClick={() => void handleCopyCli()}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-line bg-surface hover:bg-elevated text-fg cursor-pointer"
                        >
                          {copiedCli ? <Check className="w-3 h-3 text-verified" /> : <Copy className="w-3 h-3" />}
                          <span>{copiedCli ? 'Copied' : 'Copy'}</span>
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
                  aria-label="Dismiss error"
                  className="p-1 rounded text-muted hover:text-fg hover:bg-elevated cursor-pointer shrink-0"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
            )}
          </section>

          {demos.length > 0 && (
            <section className="space-y-2.5">
              <div className="flex items-center justify-between gap-2 px-1">
                <h2 className="text-xs font-medium text-muted">Try an instant demo</h2>
                <span className="text-[11px] text-muted">Pre-scanned snapshots</span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                {demos.map((demo) => {
                  const fileLabel = demo.truncated && demo.total_code_files > demo.files_scanned
                    ? `${demo.files_scanned}/${demo.total_code_files} files`
                    : `${demo.files_scanned} files`;
                  return (
                    <button
                      key={demo.slug}
                      type="button"
                      disabled={isLoading}
                      onClick={() => onSelectDemo(demo.slug)}
                      className="group flex flex-col items-start gap-1.5 p-3.5 rounded-xl border border-line bg-surface hover:border-accent hover:bg-elevated text-left cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                    >
                      <div className="w-full flex items-center justify-between gap-2">
                        <span className="text-sm font-semibold text-fg group-hover:text-accent transition-colors">
                          {demo.name}
                        </span>
                        <ArrowRight className="w-3.5 h-3.5 text-muted group-hover:text-accent transition-colors shrink-0" />
                      </div>
                      <span className="font-mono text-[11px] text-muted truncate w-full">{demo.repo}</span>
                      <div className="flex items-center gap-1.5 pt-0.5 text-[10px]">
                        <span className="px-1.5 py-0.5 rounded bg-canvas border border-line text-muted tabular-nums">
                          {fileLabel}
                        </span>
                        {demo.truncated && (
                          <span className="px-1.5 py-0.5 rounded border border-dashed border-inferred text-inferred">
                            Partial
                          </span>
                        )}
                      </div>
                    </button>
                  );
                })}
              </div>
            </section>
          )}
        </div>
      </main>

      <footer className="w-full max-w-5xl mx-auto px-5 py-4 flex flex-wrap items-center justify-between gap-2 text-xs text-muted shrink-0">
        <span>No signup required &middot; Shareable links &middot; Export Mermaid, SVG &amp; PNG</span>
        <button
          type="button"
          onClick={() => onOpenSettings('help')}
          className="text-muted hover:text-accent hover:underline cursor-pointer transition-colors"
        >
          Need help? Open Guide
        </button>
      </footer>
    </div>
  );
}
