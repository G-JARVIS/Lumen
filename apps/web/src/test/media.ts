/** Controllable matchMedia for tests: viewport width and prefers-reduced-motion. */
const DEFAULTS = { width: 1440, reducedMotion: false };
export const media = { ...DEFAULTS };

export function setMedia(next: Partial<typeof DEFAULTS>): void {
  Object.assign(media, next);
}

export function resetMedia(): void {
  Object.assign(media, DEFAULTS);
}

function evaluate(query: string): boolean {
  if (query.includes('prefers-reduced-motion: reduce')) return media.reducedMotion;
  const min = /min-width:\s*(\d+)px/.exec(query);
  if (min) return media.width >= Number(min[1]);
  const max = /max-width:\s*(\d+)px/.exec(query);
  if (max) return media.width <= Number(max[1]);
  return false;
}

export function installMatchMedia(): void {
  window.matchMedia = (query: string): MediaQueryList =>
    ({
      get matches() {
        return evaluate(query);
      },
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    }) as MediaQueryList;
}
