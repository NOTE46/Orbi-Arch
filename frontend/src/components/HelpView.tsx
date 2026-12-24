import { Activity, Copy, Cpu, GitCompareArrows, Keyboard, Package, Route, ShieldCheck, Terminal } from 'lucide-react';

export interface HelpViewProps {
  onNewSession: () => void;
  onOpenSettings: () => void;
  onOpenLanguages: () => void;
}

const SHORTCUTS = [
  { label: 'Fit the entire graph to screen', key: 'F' },
  { label: 'Toggle full-screen graph mode', key: 'Shift+F' },
  { label: 'Hide or show the right Inspector panel', key: 'I' },
  { label: 'Clear selection, exit LLD to HLD, or exit full-screen', key: 'Esc' },
  { label: 'Open LLD on a container or jump to external node', key: 'Double-click' },
  { label: 'Reposition any node (saved automatically; reset via toolbar)', key: 'Drag' },
];

const CLI_COMMANDS = [
  {
    cmd: 'orbi-arch scan . --open',
    desc: 'Scan the repo, store the session locally, start the 127.0.0.1 server, and open the graph directly in your browser.',
  },
  {
    cmd: 'orbi-arch check .',
    desc: 'Evaluate repo-root .orbiarch.toml rules (exit 0 pass or absent config, 1 violation, 2 invalid config).',
  },
  {
    cmd: 'orbi-arch diff HEAD~1 HEAD --format markdown',
    desc: 'Diff verified graphs via clean temporary git worktrees and emit compact PR comment Markdown.',
  },
];

const PRIVACY_POINTS = [
  'Server binds strictly to 127.0.0.1 (loopback only, never exposed to LAN) with Origin CSRF protection.',
  'Offline Tree-sitter AST parsing runs locally at 0 tokens; .env, private keys, node_modules, and symlink escapes are blocked.',
  'API keys are write-only in your OS Credential Manager — never stored in SQLite or returned to the browser.',
  'Optional local (Ollama / llama.cpp) or cloud AI receives structural metadata only — never raw source code.',
];

export function HelpView({ onNewSession, onOpenSettings, onOpenLanguages }: HelpViewProps) {
  return (
    <div className="h-full overflow-y-auto px-6 py-8 md:px-10">
      <div className="mx-auto max-w-4xl space-y-6">
        <header className="flex flex-wrap items-end justify-between gap-4 pb-3 border-b border-line">
          <div>
            <div className="flex items-center gap-2.5 flex-wrap">
              <h1 className="text-2xl font-semibold tracking-tight text-fg">Help &amp; Reference</h1>
              <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-elevated text-muted border border-line">
                v0.3.5
              </span>
            </div>
            <p className="text-xs sm:text-sm text-muted mt-1">
              Local-first HLD/LLD architecture maps, 0-token graph analysis, rule checks, and Git diffs.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button" onClick={onNewSession}
              className="bg-surface border border-line hover:bg-elevated text-xs font-medium text-fg rounded-lg px-3 py-1.5 transition-colors cursor-pointer"
            >
              New Scan
            </button>
            <button
              type="button" onClick={onOpenLanguages}
              className="bg-surface border border-line hover:bg-elevated text-xs font-medium text-fg rounded-lg px-3 py-1.5 transition-colors cursor-pointer"
            >
              Language Packs
            </button>
            <button
              type="button" onClick={onOpenSettings}
              className="bg-surface border border-line hover:bg-elevated text-xs font-medium text-fg rounded-lg px-3 py-1.5 transition-colors cursor-pointer"
            >
              Settings
            </button>
          </div>
        </header>

        {/* Navigating the Graph */}
        <section className="space-y-3">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-muted">Navigating the Graph</h2>
          <div className="bg-surface border border-line rounded-xl p-5 space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="border border-line rounded-lg p-3.5 space-y-1.5 bg-canvas">
                <div className="flex items-center gap-2">
                  <div className="w-8 border-t-2 border-verified" />
                  <span className="text-xs font-semibold text-verified">Verified Edge (AST)</span>
                </div>
                <p className="text-xs text-muted leading-relaxed">
                  Solid green line — proven from static imports. Click an edge to inspect <code className="font-mono text-fg">file:line</code> evidence and jump straight to VS Code or GitHub.
                </p>
              </div>
              <div className="border border-line rounded-lg p-3.5 space-y-1.5 bg-canvas">
                <div className="flex items-center gap-2">
                  <div className="w-8 border-t-2 border-dashed border-inferred" />
                  <span className="text-xs font-semibold text-inferred">Inferred Edge (Optional AI)</span>
                </div>
                <p className="text-xs text-muted leading-relaxed">
                  Dashed amber line — runtime relationships suggested by the optional Strong-tier model with a reason. Never modifies or replaces Verified edges.
                </p>
              </div>
              <div className="border border-line rounded-lg p-3.5 space-y-1.5 bg-canvas">
                <span className="text-xs font-semibold text-fg">HLD Overview &amp; LLD Drill-Down</span>
                <p className="text-xs text-muted leading-relaxed">
                  Start at the high-level container overview, then double-click any container (or click Open LLD) to inspect files, symbols, and external boundaries. Test files stay isolated in <span className="font-mono text-fg">Tests</span>.
                </p>
              </div>
              <div className="border border-line rounded-lg p-3.5 space-y-1.5 bg-canvas">
                <span className="text-xs font-semibold text-fg">Focus &amp; Re-scan</span>
                <p className="text-xs text-muted leading-relaxed">
                  Click any node or edge to dim unrelated modules and focus on direct neighbors. Use <strong className="text-fg">Re-scan</strong> in the header to refresh code truth while preserving dragged positions and custom renames.
                </p>
              </div>
            </div>
            <p className="text-xs text-muted leading-relaxed pt-3 border-t border-line">
              <strong className="text-fg">New in v0.3.5:</strong> AST-verified <strong className="text-fg">Frontend &harr; Backend API route linking</strong> maps <code className="font-mono text-fg">/api/...</code> calls to backend route handlers as verified edges at 0 tokens (incl. FastAPI <code className="font-mono text-fg">include_router</code> prefixes), and the 1-click <strong className="text-fg">Diff Last Commit</strong> header button compares <code className="font-mono text-fg">HEAD~1</code> to <code className="font-mono text-fg">HEAD</code> on local Git repositories.
            </p>
          </div>
        </section>

        {/* Analysis, Rules & Diff Drawer (v0.3.5) */}
        <section className="space-y-3">
          <div className="flex items-center gap-2">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-muted">Analysis, Rules &amp; Diff Drawer</h2>
            <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-elevated text-accent border border-line">v0.3.5</span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div className="bg-surface border border-line rounded-xl p-4 space-y-2">
              <div className="flex items-center gap-2">
                <Activity className="w-4 h-4 text-accent shrink-0" />
                <h3 className="text-sm font-semibold text-fg">Analysis Tab</h3>
              </div>
              <p className="text-xs text-muted leading-relaxed">
                Inspect Tarjan circular dependencies with <strong className="text-fg">Highlight Loop</strong>, rank coupling via the Hotspots table (<span className="font-mono text-fg">Ca</span>, <span className="font-mono text-fg">Ce</span>, Instability <span className="font-mono text-fg">I</span>, Blast Radius), and trace connections with the <strong className="text-fg">Shortest Path</strong> finder.
              </p>
            </div>
            <div className="bg-surface border border-line rounded-xl p-4 space-y-2">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-verified shrink-0" />
                <h3 className="text-sm font-semibold text-fg">Rules Tab</h3>
              </div>
              <p className="text-xs text-muted leading-relaxed">
                Evaluate repo-root <code className="font-mono text-fg">.orbiarch.toml</code> invariants (<code className="font-mono text-fg">max_cycles</code>, <code className="font-mono text-fg">max_fan_out</code>, and <code className="font-mono text-fg">forbid</code> edges) against verified imports, with one-click canvas violation highlights.
              </p>
            </div>
            <div className="bg-surface border border-line rounded-xl p-4 space-y-2">
              <div className="flex items-center gap-2">
                <GitCompareArrows className="w-4 h-4 text-accent shrink-0" />
                <h3 className="text-sm font-semibold text-fg">Diff Tab</h3>
              </div>
              <p className="text-xs text-muted leading-relaxed">
                Compare local Git refs (<code className="font-mono text-fg">HEAD~1</code> to <code className="font-mono text-fg">HEAD</code>) using clean temporary worktrees without touching your working tree. Overlay added edges on the canvas and copy PR comment Markdown.
              </p>
            </div>
          </div>
        </section>

        {/* Inspector & Coding-Agent Export */}
        <section className="space-y-3">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-muted">Inspector &amp; Coding-Agent Export</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="bg-surface border border-line rounded-xl p-4 space-y-2">
              <div className="flex items-center gap-2">
                <Route className="w-4 h-4 text-accent shrink-0" />
                <h3 className="text-sm font-semibold text-fg">Highlight Blast Radius</h3>
              </div>
              <p className="text-xs text-muted leading-relaxed">
                From any selected container or file in the Inspector, trace all downstream dependents transitively impacted by a change and highlight them directly on the canvas.
              </p>
            </div>
            <div className="bg-surface border border-line rounded-xl p-4 space-y-2">
              <div className="flex items-center gap-2">
                <Copy className="w-4 h-4 text-accent shrink-0" />
                <h3 className="text-sm font-semibold text-fg">Copy Refactor Context</h3>
              </div>
              <p className="text-xs text-muted leading-relaxed">
                Copy a compact Markdown snippet of the selected node or cycle, its 1-hop verified subgraph, and <code className="font-mono text-fg">file:line</code> evidence to paste straight into a coding agent prompt. Header <strong className="text-fg">Export</strong> also outputs Mermaid, SVG, 2x PNG, and JSON.
              </p>
            </div>
          </div>
        </section>

        {/* CLI Quick Reference */}
        <section className="space-y-3">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-muted">CLI Quick Reference</h2>
          <div className="bg-surface border border-line rounded-xl p-5 space-y-3">
            <div className="flex items-center gap-2">
              <Terminal className="w-4 h-4 text-accent shrink-0" />
              <h3 className="text-sm font-semibold text-fg">Run Locally or in CI</h3>
            </div>
            <div className="space-y-2.5">
              {CLI_COMMANDS.map(({ cmd, desc }) => (
                <div key={cmd} className="p-3 rounded-lg border border-line bg-canvas space-y-1">
                  <code className="block font-mono text-xs text-fg break-all select-text">{cmd}</code>
                  <p className="text-xs text-muted leading-relaxed">{desc}</p>
                </div>
              ))}
            </div>
            <p className="text-[11px] text-muted">
              Common flags: <code className="font-mono text-fg">--scope hld|lld</code>, <code className="font-mono text-fg">--json</code>, <code className="font-mono text-fg">--port</code>, <code className="font-mono text-fg">--config</code>, <code className="font-mono text-fg">--repo</code>, and <code className="font-mono text-fg">--no-color</code>.
            </p>
          </div>
        </section>

        {/* Language Packs & Optional 2-Tier AI */}
        <section className="space-y-3">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-muted">Language Packs &amp; Optional AI</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="bg-surface border border-line rounded-xl p-4 space-y-2">
              <div className="flex items-center gap-2">
                <Package className="w-4 h-4 text-accent shrink-0" />
                <h3 className="text-sm font-semibold text-fg">Offline Language Packs</h3>
              </div>
              <p className="text-xs text-muted leading-relaxed">
                Manage prebuilt Tree-sitter grammars (<span className="text-fg font-medium">Python, TypeScript/JS incl. Vue &amp; Svelte SFC, C/C++, Java, Go, Rust, C#, Kotlin, PHP, Dart</span>) in <span className="text-fg font-medium">Settings &rarr; Languages</span>. Zero silent background downloads.
              </p>
            </div>
            <div className="bg-surface border border-line rounded-xl p-4 space-y-2">
              <div className="flex items-center gap-2">
                <Cpu className="w-4 h-4 text-accent shrink-0" />
                <h3 className="text-sm font-semibold text-fg">Optional 2-Tier AI</h3>
              </div>
              <p className="text-xs text-muted leading-relaxed">
                Fast tier adds SHA-256 cached summaries; Strong tier suggests dashed inferred links. Supports <span className="font-mono text-fg">Ollama (:11434)</span>, <span className="font-mono text-fg">llama.cpp (:8080)</span>, OpenAI, Anthropic, and Custom endpoints.
              </p>
            </div>
          </div>
        </section>

        {/* Shortcuts & Privacy */}
        <section className="space-y-3">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-muted">Shortcuts &amp; Privacy</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="bg-surface border border-line rounded-xl p-5 space-y-3">
              <div className="flex items-center gap-2">
                <Keyboard className="w-4 h-4 text-accent shrink-0" />
                <h3 className="text-sm font-semibold text-fg">Canvas Shortcuts</h3>
              </div>
              <div className="text-xs text-muted space-y-2">
                {SHORTCUTS.map(({ label, key }) => (
                  <div key={key} className="flex items-center justify-between gap-3">
                    <span>{label}</span>
                    <kbd className="rounded border border-line bg-canvas px-1.5 py-0.5 font-mono text-[11px] text-fg shrink-0">{key}</kbd>
                  </div>
                ))}
              </div>
            </div>
            <div className="bg-surface border border-line rounded-xl p-5 space-y-3">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-verified shrink-0" />
                <h3 className="text-sm font-semibold text-fg">Privacy &amp; Local-First Model</h3>
              </div>
              <ul className="text-xs text-muted space-y-2 leading-relaxed">
                {PRIVACY_POINTS.map((pt, i) => (
                  <li key={i} className="flex items-start gap-2">
                    <span className="w-1.5 h-1.5 rounded-full bg-accent mt-1.5 shrink-0" />
                    <span>{pt}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}

export default HelpView;
