import { useState } from 'react';

import { setTheme } from '../design/theme';
import { useFontsReady, usePrefersReducedMotion, useTheme } from './hooks';
import { MotionSection } from './MotionSection';
import { PaletteSection } from './PaletteSection';
import { ShapeSection } from './ShapeSection';
import { TypeSection } from './TypeSection';

/** Dev-only reference for the Lumen design tokens. Rendered at /dev/tokens in `vite dev` only. */
export default function TokensPage() {
  const theme = useTheme();
  const reduced = usePrefersReducedMotion();
  const fontsReady = useFontsReady();
  const [grain, setGrain] = useState(document.documentElement.dataset.grain !== 'off');

  const toggleGrain = (on: boolean) => {
    document.documentElement.dataset.grain = on ? 'on' : 'off';
    setGrain(on);
  };

  return (
    <main className="mx-auto max-w-6xl px-5 py-10 sm:px-8">
      <header className="flex flex-wrap items-end justify-between gap-6 pb-10">
        <div>
          <p className="text-caption font-medium uppercase text-ink-muted">Lumen · /dev/tokens</p>
          <h1 className="mt-2 font-display-optical text-display">Design tokens</h1>
          <p className="mt-3 max-w-xl text-body text-ink-muted">
            Calm editorial, data-forward. Colour, type, shape and motion as implemented — every
            value on this page is read from the live CSS.
          </p>
        </div>
        <div className="flex flex-col items-start gap-3 sm:items-end">
          <div
            role="radiogroup"
            aria-label="Theme"
            className="inline-flex rounded-full border border-border-strong bg-surface p-1"
          >
            {(['light', 'dark'] as const).map((t) => (
              <button
                key={t}
                type="button"
                role="radio"
                aria-checked={theme === t}
                onClick={() => setTheme(t)}
                className={`rounded-full px-4 py-1.5 text-body-sm font-medium capitalize ${
                  theme === t ? 'bg-accent text-on-accent' : 'text-ink-muted'
                }`}
              >
                {t}
              </button>
            ))}
          </div>
          <p className="text-caption text-ink-muted" data-testid="reduced-motion">
            prefers-reduced-motion:{' '}
            <strong className="text-ink">{reduced ? 'reduce' : 'no-preference'}</strong>
            {' · '}fonts: <strong className="text-ink">{fontsReady ? 'loaded' : 'loading'}</strong>
          </p>
        </div>
      </header>

      <PaletteSection theme={theme} />
      <TypeSection fontsReady={fontsReady} />
      <ShapeSection grain={grain} onGrain={toggleGrain} />
      <MotionSection reduced={reduced} />
    </main>
  );
}
