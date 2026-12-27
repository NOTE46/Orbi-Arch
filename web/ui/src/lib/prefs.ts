import { clampCustomFontSize } from '@shared/lib/theme';
import type { FontSizeMode, ThemeMode } from '@shared/types/schema';

export interface WebDisplayPrefs {
  theme: ThemeMode;
  fontSize: FontSizeMode;
  customFontSize: number;
}

const KEY_THEME = 'orbi.web.theme';
const KEY_FONT_SIZE = 'orbi.web.fontSize';
const KEY_CUSTOM_PX = 'orbi.web.customFontSize';

const VALID_THEMES = new Set<ThemeMode>(['light', 'dark', 'system']);
const VALID_FONT_SIZES = new Set<FontSizeMode>(['auto', 'sm', 'md', 'lg', 'custom']);

export const DEFAULT_DISPLAY_PREFS: WebDisplayPrefs = {
  theme: 'dark',
  fontSize: 'auto',
  customFontSize: 18,
};

function readStorage(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStorage(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Storage may be unavailable in private browsing
  }
}

export function loadDisplayPrefs(): WebDisplayPrefs {
  if (typeof window === 'undefined') return DEFAULT_DISPLAY_PREFS;
  const rawTheme = readStorage(KEY_THEME) as ThemeMode | null;
  const rawFont = readStorage(KEY_FONT_SIZE) as FontSizeMode | null;
  const rawPx = readStorage(KEY_CUSTOM_PX);
  const parsedPx = rawPx !== null ? Number.parseInt(rawPx, 10) : Number.NaN;

  return {
    theme: rawTheme && VALID_THEMES.has(rawTheme) ? rawTheme : DEFAULT_DISPLAY_PREFS.theme,
    fontSize: rawFont && VALID_FONT_SIZES.has(rawFont) ? rawFont : DEFAULT_DISPLAY_PREFS.fontSize,
    customFontSize: Number.isFinite(parsedPx)
      ? clampCustomFontSize(parsedPx)
      : DEFAULT_DISPLAY_PREFS.customFontSize,
  };
}

export function saveDisplayPrefs(prefs: WebDisplayPrefs): void {
  if (typeof window === 'undefined') return;
  writeStorage(KEY_THEME, prefs.theme);
  writeStorage(KEY_FONT_SIZE, prefs.fontSize);
  writeStorage(KEY_CUSTOM_PX, String(clampCustomFontSize(prefs.customFontSize)));
}
