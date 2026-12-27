import { useEffect, useState } from 'react';
import { HelpCircle, SlidersHorizontal, X } from 'lucide-react';
import {
  clampCustomFontSize,
  MAX_CUSTOM_FONT_PX,
  MIN_CUSTOM_FONT_PX,
} from '@shared/lib/theme';
import type { FontSizeMode, ThemeMode } from '@shared/types/schema';
import type { WebDisplayPrefs } from '../lib/prefs';

export type SettingsModalTab = 'display' | 'help';

export interface WebSettingsModalProps {
  open: boolean;
  initialTab: SettingsModalTab;
  prefs: WebDisplayPrefs;
  onUpdatePrefs: (next: WebDisplayPrefs) => void;
  onClose: () => void;
}

const THEMES: Array<{ id: ThemeMode; label: string; desc: string }> = [
  { id: 'dark', label: 'Dark', desc: 'Low-glare charcoal canvas' },
  { id: 'light', label: 'Light', desc: 'Clean high-contrast daylight' },
  { id: 'system', label: 'System', desc: 'Follow OS appearance' },
];

const FONT_SIZES: Array<{ id: FontSizeMode; label: string; desc: string }> = [
  { id: 'auto', label: 'Auto', desc: 'Scales with viewport' },
  { id: 'sm', label: 'Small', desc: '16px base' },
  { id: 'md', label: 'Medium', desc: '18px base' },
  { id: 'lg', label: 'Large', desc: '20px base' },
  { id: 'custom', label: 'Custom', desc: '14–26px' },
];

const SUPPORTED_LANGUAGES = [
  'Python',
  'TypeScript / JavaScript',
  'Vue / Svelte',
  'C / C++',
  'Java',
  'Go',
  'Rust',
  'C#',
  'Kotlin',
  'PHP',
  'Dart',
];

export function WebSettingsModal({
  open,
  initialTab,
  prefs,
  onUpdatePrefs,
  onClose,
}: WebSettingsModalProps) {
  const [tab, setTab] = useState<SettingsModalTab>(initialTab);
  const [draftCustomPx, setDraftCustomPx] = useState(String(prefs.customFontSize));

  useEffect(() => {
    if (open) {
      setTab(initialTab);
      setDraftCustomPx(String(prefs.customFontSize));
    }
  }, [open, initialTab, prefs.customFontSize]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const commitCustomPx = (raw: string) => {
    const clamped = clampCustomFontSize(Number.parseInt(raw, 10));
    setDraftCustomPx(String(clamped));
    onUpdatePrefs({ ...prefs, fontSize: 'custom', customFontSize: clamped });
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="web-settings-title"
        className="w-full max-w-2xl max-h-[85vh] flex flex-col rounded-2xl border border-line bg-surface text-fg shadow-xl overflow-hidden"
      >
        <div className="flex items-center justify-between gap-3 px-5 py-4 border-b border-line shrink-0">
          <div className="flex items-center gap-2">
            {tab === 'display' ? (
              <SlidersHorizontal className="w-4 h-4 text-accent" />
            ) : (
              <HelpCircle className="w-4 h-4 text-accent" />
            )}
            <h2 id="web-settings-title" className="text-base font-semibold text-fg">
              {tab === 'display' ? 'Settings' : 'Help & Guide'}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="p-1.5 rounded-lg text-muted hover:text-fg hover:bg-elevated cursor-pointer transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="px-5 pt-3 border-b border-line shrink-0">
          <div role="tablist" aria-label="Settings and help tabs" className="inline-flex gap-1 bg-elevated border border-line p-1 rounded-xl mb-3">
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'display'}
              onClick={() => setTab('display')}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium cursor-pointer transition-colors ${
                tab === 'display' ? 'bg-surface text-fg border border-line' : 'text-muted hover:text-fg'
              }`}
            >
              Display
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'help'}
              onClick={() => setTab('help')}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium cursor-pointer transition-colors ${
                tab === 'help' ? 'bg-surface text-fg border border-line' : 'text-muted hover:text-fg'
              }`}
            >
              Help &amp; Guide
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-5 text-xs">
          {tab === 'display' ? (
            <>
              <section className="space-y-2.5">
                <h3 className="text-sm font-medium text-fg">Interface Theme</h3>
                <div role="radiogroup" aria-label="Theme selection" className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                  {THEMES.map(({ id, label, desc }) => {
                    const selected = prefs.theme === id;
                    return (
                      <button
                        key={id}
                        type="button"
                        role="radio"
                        aria-checked={selected}
                        onClick={() => onUpdatePrefs({ ...prefs, theme: id })}
                        className={`flex flex-col items-start gap-1 p-3.5 rounded-xl border text-left cursor-pointer transition-colors ${
                          selected ? 'border-accent bg-elevated text-fg' : 'border-line bg-canvas text-muted hover:text-fg'
                        }`}
                      >
                        <span className="text-sm font-medium text-fg">{label}</span>
                        <span className="text-[11px] text-muted">{desc}</span>
                      </button>
                    );
                  })}
                </div>
              </section>

              <section className="space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-medium text-fg">Font Size</h3>
                  <span className="text-[11px] text-muted">Scales labels, cards, and panels globally</span>
                </div>
                <div role="radiogroup" aria-label="Font size selection" className="grid grid-cols-2 sm:grid-cols-5 gap-2">
                  {FONT_SIZES.map(({ id, label, desc }) => {
                    const selected = prefs.fontSize === id;
                    const sub = id === 'custom' ? `${prefs.customFontSize}px` : desc;
                    return (
                      <button
                        key={id}
                        type="button"
                        role="radio"
                        aria-checked={selected}
                        onClick={() => onUpdatePrefs({ ...prefs, fontSize: id })}
                        className={`flex flex-col items-start gap-0.5 p-3 rounded-xl border text-left cursor-pointer transition-colors ${
                          selected ? 'border-accent bg-elevated text-fg' : 'border-line bg-canvas text-muted hover:text-fg'
                        }`}
                      >
                        <span className="text-xs font-medium text-fg">{label}</span>
                        <span className="text-[10px] text-muted">{sub}</span>
                      </button>
                    );
                  })}
                </div>

                {prefs.fontSize === 'custom' && (
                  <div className="flex flex-wrap items-center gap-3 p-3.5 rounded-xl border border-line bg-canvas">
                    <label htmlFor="web-custom-font-range" className="font-medium text-fg shrink-0">
                      Custom base size
                    </label>
                    <input
                      id="web-custom-font-range"
                      type="range"
                      min={MIN_CUSTOM_FONT_PX}
                      max={MAX_CUSTOM_FONT_PX}
                      step={1}
                      value={prefs.customFontSize}
                      onChange={(e) => commitCustomPx(e.target.value)}
                      className="flex-1 min-w-[120px] accent-[var(--accent)] cursor-pointer"
                    />
                    <div className="flex items-center gap-1.5">
                      <input
                        id="web-custom-font-input"
                        type="number"
                        min={MIN_CUSTOM_FONT_PX}
                        max={MAX_CUSTOM_FONT_PX}
                        step={1}
                        aria-label="Custom font size in pixels"
                        value={draftCustomPx}
                        onChange={(e) => {
                          const val = e.target.value;
                          setDraftCustomPx(val);
                          const parsed = Number.parseInt(val, 10);
                          if (Number.isFinite(parsed) && parsed >= MIN_CUSTOM_FONT_PX && parsed <= MAX_CUSTOM_FONT_PX) {
                            onUpdatePrefs({ ...prefs, fontSize: 'custom', customFontSize: parsed });
                          }
                        }}
                        onBlur={() => commitCustomPx(draftCustomPx)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') commitCustomPx(draftCustomPx);
                        }}
                        className="w-16 px-2 py-1 rounded-lg border border-line bg-surface text-fg font-mono text-xs focus:border-accent"
                      />
                      <span className="text-muted text-[11px]">px ({MIN_CUSTOM_FONT_PX}–{MAX_CUSTOM_FONT_PX})</span>
                    </div>
                  </div>
                )}
              </section>

              <section className="rounded-xl border border-line bg-canvas p-4 space-y-2">
                <div className="text-xs font-medium text-fg">Edge Provenance</div>
                <p className="text-[11px] text-muted leading-relaxed">
                  Every connection shown in the graph comes directly from source code imports and HTTP API routes.
                </p>
                <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border border-solid border-verified text-verified bg-surface text-[11px] font-medium">
                  <span className="w-4 h-[2px] bg-verified rounded-full" />
                  <span>Verified (Import / API Route)</span>
                </div>
              </section>
            </>
          ) : (
            <div className="space-y-3.5">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <section className="rounded-xl border border-line bg-canvas p-3.5 space-y-1.5">
                  <h3 className="font-semibold text-fg">Quick Start</h3>
                  <p className="text-muted leading-relaxed">
                    Paste any public GitHub URL or <code className="font-mono text-fg">owner/repo</code> (or pick a demo). Start in <span className="font-medium text-fg">HLD</span> for top-level modules, then click <span className="font-medium text-fg">Open LLD</span> or switch to <span className="font-medium text-fg">LLD</span> for file-level dependencies.
                  </p>
                </section>
                <section className="rounded-xl border border-line bg-canvas p-3.5 space-y-1.5">
                  <h3 className="font-semibold text-fg">Navigating the Graph</h3>
                  <p className="text-muted leading-relaxed">
                    Click any node or edge to open the <span className="font-medium text-fg">Inspector</span> with clickable GitHub <code className="font-mono text-fg">file:line</code> links. Use <span className="font-medium text-fg">Start here</span> to jump straight to key modules, dependency loops, and cross-layer API calls.
                  </p>
                </section>
              </div>

              <section className="rounded-xl border border-line bg-canvas p-4 space-y-2">
                <h3 className="font-semibold text-fg">Analysis Tools</h3>
                <ul className="space-y-1.5 text-muted leading-relaxed">
                  <li><span className="font-medium text-fg">Blast Radius:</span> Shows everything affected if a module or file changes.</li>
                  <li><span className="font-medium text-fg">Hotspots:</span> Ranks modules by incoming dependents (<code className="font-mono text-fg">Ca</code>), outgoing dependencies (<code className="font-mono text-fg">Ce</code>), and instability (<code className="font-mono text-fg">I</code>).</li>
                  <li><span className="font-medium text-fg">Cycles:</span> Highlights circular dependency loops so you can spot tightly coupled code.</li>
                  <li><span className="font-medium text-fg">Rules:</span> Evaluates <code className="font-mono text-fg">.orbiarch.toml</code> when present; shows <span className="text-inferred font-medium">Incomplete</span> on partial scans.</li>
                </ul>
              </section>

              <section className="rounded-xl border border-line bg-canvas p-4 space-y-1.5">
                <h3 className="font-semibold text-fg">Sharing &amp; Exporting</h3>
                <p className="text-muted leading-relaxed">
                  Share any graph by copying the page URL (<code className="font-mono text-fg">/?repo=owner/repo</code>), or use <span className="font-medium text-fg">Export</span> to download <span className="font-medium text-fg">Mermaid</span>, <span className="font-medium text-fg">SVG</span>, <span className="font-medium text-fg">PNG</span>, or <span className="font-medium text-fg">JSON</span>.
                </p>
              </section>

              <section className="rounded-xl border border-line bg-canvas p-4 space-y-2">
                <h3 className="font-semibold text-fg">Supported Languages</h3>
                <div className="flex flex-wrap gap-1.5">
                  {SUPPORTED_LANGUAGES.map((lang) => (
                    <span
                      key={lang}
                      className="px-2 py-0.5 rounded-md border border-line bg-surface text-[11px] text-fg"
                    >
                      {lang}
                    </span>
                  ))}
                </div>
              </section>

              <section className="rounded-xl border border-line bg-canvas p-4 space-y-1.5">
                <h3 className="font-semibold text-fg">Website Scan Limits</h3>
                <p className="text-muted leading-relaxed">
                  Public repositories only, up to <span className="text-fg font-medium">50 MB</span> archive size, <span className="text-fg font-medium">500</span> prioritized source files per scan (core code prioritized over tests and docs, marked <span className="text-inferred font-medium">Partial</span> when capped), and a <span className="text-fg font-medium">25s</span> scan timeout.
                </p>
              </section>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
