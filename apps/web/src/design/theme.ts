/**
 * Theme state lives on <html data-theme>. index.html applies it before first paint (no flash);
 * this module keeps it in sync after that. Precedence: ?theme= query > stored choice > OS preference.
 */

export type Theme = 'light' | 'dark';

const STORAGE_KEY = 'lumen.theme';

export function getTheme(): Theme {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
}

export function setTheme(theme: Theme, persist = true): void {
  document.documentElement.dataset.theme = theme;
  if (persist) {
    try {
      localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      /* storage unavailable (private mode): theme still applies for this session */
    }
  }
  window.dispatchEvent(new CustomEvent<Theme>('lumen:theme', { detail: theme }));
}

export function onThemeChange(listener: (theme: Theme) => void): () => void {
  const handler = (e: Event) => listener((e as CustomEvent<Theme>).detail);
  window.addEventListener('lumen:theme', handler);
  return () => window.removeEventListener('lumen:theme', handler);
}
